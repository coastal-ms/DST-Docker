import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { Dashboard } from '../src/pages/Dashboard'

const getLinks = vi.hoisted(() => vi.fn())
const snapshot = vi.hoisted(() => ({ value: null as Record<string, unknown> | null, error: null as string | null }))
const forceRefresh = vi.hoisted(() => vi.fn())
vi.mock('../src/api/links', () => ({ getLinks }))
vi.mock('../src/hooks/useStatus', () => ({ useStatus: () => ({ status: snapshot.value, loading: false, error: snapshot.error, forceRefresh }) }))
vi.mock('../src/router', () => ({ useNavigate: () => vi.fn() }))
vi.mock('../src/pages/dashboard/ScheduledRestarts', () => ({ ScheduledRestarts: () => null }))
vi.mock('../src/pages/dashboard/VmMemoryPressureBanner', () => ({ VmMemoryPressureBanner: () => null }))
vi.mock('../src/components/HealthRefreshControl', () => ({ HealthRefreshControl: () => null }))

const unavailable = {
  vmRunning: false, bgRunning: false,
  fileBrowser: { available: false, url: null, reason: 'VM state: Starting - start the VM first.' },
  director: { available: false, url: null, reason: 'VM state: Starting - start the VM first.' },
}
const ready = {
  vmRunning: true, bgRunning: true,
  fileBrowser: { available: true, url: 'http://192.0.2.1:18888/', reason: null },
  director: { available: true, url: 'http://192.0.2.1:31982/', reason: null },
}

beforeEach(() => { vi.useFakeTimers(); getLinks.mockReset(); localStorage.clear(); snapshot.value = null; snapshot.error = null; forceRefresh.mockReset().mockResolvedValue(undefined) })
afterEach(() => { cleanup(); vi.useRealTimers() })

describe('dashboard web interfaces after VM startup', () => {
  it('shows Docker stopping and stopped in the heartbeat despite an old map signal', async () => {
    getLinks.mockResolvedValue(ready)
    snapshot.value={hostingBackend:'docker',bg:{state:'stopping',info:{status:'stopping'},gameServers:[{map:'Survival_1',phase:'Starting',ready:'false',players:'0'}]}}
    const view=render(<Dashboard />)
    await act(async()=>{await Promise.resolve()})
    expect(screen.getByText('Game Ready State').parentElement).toHaveTextContent('Stopping')
    snapshot.value={hostingBackend:'docker',bg:{state:'stopped',info:{status:'stopped'},gameServers:[]}}
    view.rerender(<Dashboard />)
    expect(screen.getByText('Game Ready State').parentElement).toHaveTextContent('Stopped')
  })
  it('waits for the Docker gateway after Hagga Basin reports ready', async () => {
    getLinks.mockResolvedValue(ready)
    const gameServers = [{ map: 'Survival_1', phase: 'Running', ready: 'true', players: '0' }]
    snapshot.value = { hostingBackend: 'docker', bg: { state: 'running', info: { gateway: 'exited' }, gameServers } }
    const view = render(<Dashboard />)
    await act(async () => { await Promise.resolve() })
    expect(screen.getByText('Game Ready State').parentElement).toHaveTextContent('Waiting for gateway')
    snapshot.value = { hostingBackend: 'docker', bg: { state: 'running', info: { gateway: 'running' }, gameServers } }
    view.rerender(<Dashboard />)
    expect(screen.getByText('Game Ready State').parentElement).toHaveTextContent('Ready')
    expect(screen.queryByText('Waiting for gateway')).toBeNull()
  })
  it('displays a same-origin Docker File Browser link as an address that can be copied', async () => {
    getLinks.mockResolvedValue({ ...ready, fileBrowser: { available: true, url: '/api/docker/file-browser/', reason: null } })
    render(<Dashboard />)
    await act(async () => { await Promise.resolve() })
    const address = new URL('/api/docker/file-browser/', window.location.href).href
    expect(screen.getByText(address).getAttribute('href')).toBe('/api/docker/file-browser/')
  })
  it('identifies the last received status after a failed refresh and clears that warning after recovery', async () => {
    getLinks.mockResolvedValue(ready)
    snapshot.value = { ts: '2026-11-05T20:00:00Z' }
    snapshot.error = 'Connection unavailable'
    const view = render(<Dashboard />)
    await act(async () => { await Promise.resolve() })
    expect(screen.getByRole('alert').textContent).toContain('Showing the last received status')
    expect(document.querySelector('time')?.getAttribute('datetime')).toBe('2026-11-05T20:00:00Z')
    fireEvent.click(screen.getByRole('button', { name: 'Retry status refresh' }))
    expect(forceRefresh).toHaveBeenCalledTimes(1)
    snapshot.error = null
    snapshot.value = { ts: '2026-11-05T20:00:10Z' }
    view.rerender(<Dashboard />)
    expect(screen.queryByRole('alert')).toBeNull()
    expect(document.querySelector('time')?.getAttribute('datetime')).toBe('2026-11-05T20:00:10Z')
  })
  it('keeps map phase details visible during startup and stopping without suggesting a memory change', async () => {
    getLinks.mockResolvedValue(ready)
    snapshot.value = { bg: { state: 'stopping', info: { status: 'Reconciling' }, gameServers: [
      { map: 'Survival_1', phase: 'Stopping', ready: 'false', players: '0', age: '2m' },
    ] } }
    const view = render(<Dashboard />)
    await act(async () => { await Promise.resolve() })
    expect(screen.getAllByText('Stopping').length).toBeGreaterThan(1)
    expect(screen.getAllByText('Hagga Basin')).toHaveLength(2)
    expect(screen.queryByText('Battlegroup must be running.')).toBeNull()
    expect(screen.queryByText(/Check VM Startup\/Minimum RAM/)).toBeNull()
    snapshot.value = { bg: { state: 'starting', info: { status: 'Healthy' }, gameServers: [
      { map: 'Survival_1', phase: 'PostLandscapePhysics', ready: 'false', players: '0', age: '2m' },
    ] } }
    view.rerender(<Dashboard />)
    expect(screen.getAllByText('Starting').length).toBeGreaterThan(1)
    expect(screen.getAllByText('PostLandscapePhysics').length).toBeGreaterThan(0)
  })
  it('recovers the initial Starting response without a click and stops polling on unmount', async () => {
    getLinks.mockResolvedValueOnce(unavailable).mockResolvedValue(ready)
    const view = render(<Dashboard />)
    await act(async () => { await Promise.resolve() })
    expect(screen.getAllByText('VM state: Starting - start the VM first.')).toHaveLength(2)
    await act(async () => { await vi.advanceTimersByTimeAsync(60_000) })
    expect(screen.queryByText('VM state: Starting - start the VM first.')).toBeNull()
    expect(getLinks).toHaveBeenCalledTimes(2)
    expect(screen.getAllByRole('link', { name: /Open/ })).toHaveLength(2)
    view.unmount()
    await act(async () => { await vi.advanceTimersByTimeAsync(120_000) })
    expect(getLinks).toHaveBeenCalledTimes(2)
  })

  it('does not overlap a slow initial link request with polling', async () => {
    let resolveInitial!: (value: typeof ready) => void
    getLinks.mockImplementationOnce(() => new Promise(resolve => { resolveInitial = resolve })).mockResolvedValue(ready)
    render(<Dashboard />)
    await act(async () => { await vi.advanceTimersByTimeAsync(120_000) })
    expect(getLinks).toHaveBeenCalledTimes(1)
    await act(async () => { resolveInitial(ready); await Promise.resolve() })
    await act(async () => { await vi.advanceTimersByTimeAsync(60_000) })
    expect(getLinks).toHaveBeenCalledTimes(2)
  })
})
