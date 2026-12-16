"""Persistent game resource allocations and admission within the Linux host."""
import math
import os
import time
from pathlib import Path

GIB = 1024 ** 3
SERVICE_RESERVE = 2 * GIB


def host_capacity():
    counters = {line.split(':', 1)[0]: int(line.split(':', 1)[1].split()[0]) * 1024
                for line in Path('/proc/meminfo').read_text().splitlines() if line.startswith(('MemTotal:', 'MemAvailable:', 'SwapTotal:', 'SwapFree:'))}
    memory = counters['MemTotal']
    cpus = float(len(os.sched_getaffinity(0)) if hasattr(os, 'sched_getaffinity') else os.cpu_count() or 1)
    try:
        limit = Path('/sys/fs/cgroup/memory.max').read_text().strip()
        if limit != 'max': memory = min(memory, int(limit))
        quota, period = Path('/sys/fs/cgroup/cpu.max').read_text().split()
        if quota != 'max': cpus = min(cpus, int(quota) / int(period))
    except FileNotFoundError:
        pass
    result = {'memoryBytes': memory, 'availableBytes': min(memory, counters['MemAvailable']), 'cpus': cpus}
    if 'SwapTotal' in counters and 'SwapFree' in counters:
        result.update(swapTotalBytes=counters['SwapTotal'], swapFreeBytes=counters['SwapFree'])
    return result


def snapshot(state, engine):
    host = host_capacity()
    policy = state.get('resourcePolicy', {})
    available_budget = max(1, math.floor(host['memoryBytes'] / GIB) - 2)
    configured_memory = policy.get('memoryGiB')
    memory = min(configured_memory, available_budget) if configured_memory is not None else available_budget
    maps = []
    reserved_memory = 0
    reserved_cpu = 0
    for row in state.get('worldPlan', {}).get('maps', []):
        running = 0
        for partition in row['partitions']:
            entry = state.get('services', {}).get('game-' + str(partition))
            if entry and engine.assert_owned(entry['id'], state['id'], 'game-' + str(partition))['State']['Status'] == 'running':
                running += 1
        cpu = state.get('mapCpuOverrides', {}).get(row['map'])
        maps.append({'map': row['map'], 'memoryGiB': row['memoryBytes'] / GIB, 'cpus': cpu,
                     'runningInstances': running, 'initialInstances': row['initialReplicas']})
        reserved_memory += running * row['memoryBytes']
        reserved_cpu += running * (cpu or 0)
    return {'host': host, 'observedAt': time.time(), 'memoryGiB': memory, 'configuredMemoryGiB': configured_memory,
            'memoryBalancingEnabled': state.get('memoryBalancingEnabled', False), 'cpuCount': host['cpus'], 'serviceReserveGiB': 2,
            'reservedMemoryGiB': reserved_memory / GIB, 'reservedCpus': reserved_cpu,
            'configured': bool(policy), 'maps': maps, 'pending': bool(state.get('pendingResourceChange')),
            'pendingAllocation': state.get('pendingResourceChange'),
            'worldRunning': state.get('desiredState') == 'running' or any(row['runningInstances'] for row in maps)}


def validate_change(state, request, host):
    available_budget = max(1, math.floor(host['memoryBytes'] / GIB) - 2)
    memory = request.get('memoryGiB', available_budget)
    maps = request.get('maps')
    dynamic = state.get('memoryBalancingEnabled', False)
    max_budget = 4096 if dynamic else available_budget
    if memory is not None and (type(memory) is not int or not 3 <= memory <= max_budget):
        raise ValueError(f'Choose an automatic budget or a fixed server RAM budget from 3 to {max_budget} GiB.')
    per_map_maximum = min(128, memory - 2) if memory is not None else 128
    rows = {row['map']: row for row in state.get('worldPlan', {}).get('maps', [])}
    if not isinstance(maps, list) or len(maps) != len(rows):
        raise ValueError('Supply allocations for every installed map.')
    seen = set()
    memory_total = SERVICE_RESERVE
    allocations = []
    for item in maps:
        name = item.get('map') if isinstance(item, dict) else None
        if not isinstance(name,str) or name not in rows or name in seen: raise ValueError('Choose each installed map exactly once.')
        seen.add(name)
        ram, cores = item.get('memoryGiB'), item.get('cpus')
        if type(ram) not in (int,float) or not math.isfinite(ram) or not .25 <= ram <= per_map_maximum or ram*4 != int(ram*4):
            raise ValueError('Choose map RAM in 0.25 GiB steps within the server budget.')
        if cores is not None and (type(cores) not in (int, float) or not math.isfinite(cores) or not .25 <= cores <= host['cpus']):
            raise ValueError('Leave CPU shared, or choose an optional map limit between 0.25 and the CPUs available to Docker.')
        allocations.append({'map': name, 'memoryGiB': ram, 'cpus': cores})
        row = rows[name]
        # Include saved start targets, not only stock defaults.
        initial = sum(state.get('mapTargets', {}).get('game-' + str(p), 'running' if i < row['initialReplicas'] else 'stopped') == 'running'
                      for i, p in enumerate(row['partitions']))
        memory_total += initial * ram * GIB
    if memory is not None and not dynamic and memory_total > memory * GIB:
        raise ValueError('The selected startup maps exceed the available server RAM budget. Adjust their sizes or stop an unused map.')
    return {'memoryGiB': memory, 'maps': allocations}


def admit(state, engine, partitions):
    if state.get('pendingSwapChange'):raise ValueError('Retry or restore the pending Memory Swap change before starting maps.')
    if state.get('pendingResourceChange'): raise ValueError('Finish the pending resource allocation before starting maps.')
    budget = state.get('resourcePolicy', {}).get('memoryGiB')
    if budget is None: return
    selected = set(partitions)
    running=set()
    measured=0
    for component, entry in state.get('services', {}).items():
        if component.startswith('game-') and engine.assert_owned(entry['id'], state['id'], component)['State']['Status'] == 'running':
            running.add(int(component[5:]))
            measured+=engine.component_memory_usage(entry['id'],state['id'],component)
    selected-=running
    memory = SERVICE_RESERVE+measured
    for row in state['worldPlan']['maps']:
        count = len(selected.intersection(row['partitions']))
        memory += count * row['memoryBytes']
    if memory > budget * GIB:
        raise ValueError('Current map usage plus the requested map limits and service reserve exceed the configured server RAM budget.')
