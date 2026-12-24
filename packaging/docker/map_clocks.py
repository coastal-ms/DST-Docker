"""Time of day is one atomic UserGame.ini edit. Map choices are inert INI comments."""
import hashlib
import json
import math
import re

SECTION = '/Script/DuneSandbox.TimeOfDaySettings'
MAPS = ('Survival', 'DeepDesert')
MARK = ';DST-Clock '
KEYS = ('m_starttime', 'm_btimeofdayenabled')


def scan(raw):
    active = False
    for line in raw.removeprefix('\ufeff').splitlines(keepends=True):
        text = line.strip()
        if text.startswith('['):
            active = text.lower() == '[' + SECTION.lower() + ']'
        key, _, value = text.partition('=')
        yield line, key.strip().lower() if active else '', value.strip()


def valid(value):
    return type(value) is int and -1 <= value < 1440


def read(raw):
    values = dict.fromkeys(MAPS)
    fields = {}
    for line, key, value in scan(raw):
        if key in KEYS:
            fields[key] = value
        if line.startswith(MARK):
            # Older installations may still have a Polar lock. Drop it on the next save.
            parts = line.split()
            if parts[1:2] == ['PolarCap']:
                continue
            if (len(parts) != 3 or parts[1] not in MAPS or values[parts[1]] is not None
                    or not re.fullmatch(r'-1|[0-9]{1,4}', parts[2]) or not valid(int(parts[2]))):
                raise ValueError('Review the DST-Clock entries in UserGame.ini before editing time.')
            values[parts[1]] = int(parts[2])
    enabled = fields.get(KEYS[1], 'True').lower()
    if enabled not in ('true','false','0','1'):
        raise ValueError('Review the time of day switch in UserGame.ini.')
    minutes = -1
    if enabled in ('false','0'):
        hour = float(fields.get(KEYS[0], '12'))
        if not math.isfinite(hour) or not 0 <= hour < 24:
            raise ValueError('Review the start hour in UserGame.ini.')
        minutes = min(1439, round(hour * 60))
    values['global'] = minutes
    return values


def revision(values):
    return hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()


def edit(raw, request):
    current = read(raw)
    if request.get('revision') != revision(current):
        raise ValueError('Time settings changed. Reload the clock settings and try again.')
    values = request.get('clocks')
    if (not isinstance(values, dict) or set(values) != set(current)
            or not valid(values['global'])
            or any(values[m] is not None and not valid(values[m]) for m in MAPS)):
        raise ValueError('Choose a clock for each map and a time between 00:00 and 23:59.')
    replace = current['global'] != values['global']
    nl = '\r\n' if '\r\n' in raw else '\n'
    lines = []
    for line, key, _ in scan(raw):
        if line.startswith(MARK) or (replace and key in KEYS):
            continue
        lines.append(line)
    if replace:
        minute = values['global']
        settings = ['m_bTimeOfDayEnabled=True'] if minute == -1 else [
            'm_StartTime=' + str(round(minute / 60, 8)), 'm_bTimeOfDayEnabled=False']
        index = next((i for i, line in enumerate(lines) if line.strip().lower() == '[' + SECTION.lower() + ']'), None)
        if index is None:
            if lines and not lines[-1].endswith('\n'):
                lines[-1] += nl
            lines.append('[' + SECTION + ']' + nl)
            index = len(lines) - 1
        if not lines[index].endswith('\n'):
            lines[index] += nl
        lines.insert(index + 1, nl.join(settings) + nl)
    # Markers live outside the managed section so ordinary edits keep them intact.
    prefix = ''.join(MARK + m + ' ' + str(values[m]) + nl for m in MAPS if values[m] is not None)
    result = ('\ufeff' if raw.startswith('\ufeff') else '') + prefix + ''.join(lines)
    if read(result) != values:
        raise ValueError('Clock verification failed. Review the time section in UserGame.ini.')
    return result


def describe(state, engine, raw):
    values = read(raw)
    status = dict.fromkeys(MAPS, 'stopped')
    for game in state.get('worldPlan', {}).get('games', []):
        name = game['map'].split('_')[0]
        if name not in MAPS:
            continue
        component = 'game-' + str(game['partition'])
        entry = state.get('services', {}).get(component)
        if not entry or not entry.get('id'):
            continue
        try:
            observed = engine.assert_owned(entry['id'], state['id'], component)
            if observed['State']['Status'] != 'running':
                continue
            snapshot = engine.exec_internal(entry['id'], state['id'], component,
                ['cat', '/home/dune/server/DuneSandbox/Saved/.dst-effective-settings/UserGame.ini'])
            desired = values[name]
            if read(snapshot)['global'] != (values['global'] if desired is None else desired):
                status[name] = 'pending'
            elif status[name] == 'stopped':
                status[name] = 'loaded'
        except (RuntimeError, ValueError, OSError, KeyError):
            if status[name] != 'pending':
                status[name] = 'unknown'
    return {'clocks': values, 'revision': revision(values), 'status': status}
