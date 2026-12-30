import { SettingsApplyProgress } from '../src/components/SettingsApplyProgress'
import { useState } from 'react'
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { ServerSettings } from '../src/pages/ServerSettings'
import { clearSettingsApplyResult, useSettingsApplyOperation } from '../src/hooks/useSettingsApplyOperation'
import { useSettingsDraft } from '../src/pages/gameconfig/settingsApplyContext'

const state = vi.hoisted(() => ({
  managed: true, stopped: false, outsideEdit: false, fail: '', events: [] as string[],
  docker: false, hostRunning: true, api: vi.fn(), notice: '',
}))
vi.mock('../src/hooks/useStatus', () => ({ useStatusSnapshot: () => null, useStatus: () => ({
  status: { vm: { running: true }, bg: { state: state.stopped ? 'stopped' : 'running', gameServers: state.stopped ? [] : [{}] } },
  forceRefresh: async () => {},
}) }))
vi.mock('../src/api/client', async original => ({ ...await original<typeof import('../src/api/client')>(), api: state.api }))
vi.mock('../src/pages/gameconfig/StartupSettingsSync', () => ({ StartupSettingsSync: () => null }))
vi.mock('../src/pages/gameconfig/RegisTankSetup', () => ({ RegisTankSetup: () => null }))
vi.mock('../src/pages/gameconfig/ServerIniBackups', () => ({ ServerIniBackups: () => null }))
vi.mock('../src/pages/gameconfig/OfficialRetailServerSettingsCard', () => ({ OfficialRetailServerSettingsCard: ({ children }: { children: () => React.ReactNode }) => <><Draft id="official" />{children()}</> }))
vi.mock('../src/pages/GameConfig', () => ({ GameConfig: () => <Draft id="advanced" /> }))

function Draft({ id }: { id: string }) {
  const [value, setValue] = useState('old')
  useSettingsDraft(id, {
    ready: true,
    changes: value === 'old' ? [] : [{ label: id, before: 'old', after: value, target: 'Server only' }],
    validate: async () => { if (state.outsideEdit) throw new Error('Outside edit detected') },
    apply: async () => {
      state.events.push(`save:${id}:${value}`)
      if (state.fail === id) throw new Error(`${id} write failed`)
      setValue('old')
      if (state.notice) return { notice: state.notice, needsPlayerIni: true }
    },
  })
  return <input aria-label={`${id} value`} value={value} onChange={e => setValue(e.target.value)} />
}

beforeEach(() => {
  clearSettingsApplyResult()
  state.managed = true; state.stopped = false; state.outsideEdit = false; state.fail = ''; state.events = []
  state.docker = false; state.hostRunning = true; state.notice = ''
  state.api.mockReset().mockImplementation(async (path: string, options?: RequestInit) => {
    if (path === '/api/gameconfig/retail-startup-sync') return { enabled: state.managed }
    if (path === '/api/status/refresh') return {
      ...(state.docker ? { hostingBackend: 'docker', host: { running: state.hostRunning, kind: 'docker' } } : {}),
      vm: { running: !state.docker }, bg: { state: state.stopped ? 'stopped' : 'running', gameServers: state.stopped ? [] : [{}] },
    }
    if (path.startsWith('/api/commands/run/stop')) { state.events.push('stop'); state.stopped = true; return { ok: true } }
    if (path.startsWith('/api/gameconfig/reload-pods')) { state.events.push('deploy:start'); expect(JSON.parse(options?.body as string)).toEqual({ startStopped: true }); return { message: 'Start launched' } }
    throw new Error(`Unexpected ${path}`)
  })
})
afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllEnvs() })

async function editBothAndReview() {
  fireEvent.change(screen.getByLabelText('official value'), { target: { value: 'official draft' } })
  fireEvent.click(screen.getByRole('button', { name: 'Advanced server controls' }))
  fireEvent.change(screen.getByLabelText('advanced value'), { target: { value: 'advanced draft' } })
  fireEvent.click(screen.getByRole('button', { name: /Review & Apply/ }))
  return await screen.findByRole('alertdialog')
}

it('reviews both drafts, preserves them across tabs, and stops before writing and deploying once', async () => {
  render(<ServerSettings />)
  const dialog = await editBothAndReview()
  expect(dialog).toHaveTextContent('old → official draft')
  expect(dialog).toHaveTextContent('old → advanced draft')
  expect(state.events).toEqual([])
  fireEvent.click(within(dialog).getByRole('button', { name: 'Save & start battlegroup' }))
  fireEvent.click(screen.getByRole('button', { name: 'Applying settings… (2)' }))
  await waitFor(() => expect(state.events).toEqual(['stop', 'save:official:official draft', 'save:advanced:advanced draft', 'deploy:start']), { timeout: 4000 })
  expect(await screen.findByRole('status')).toHaveTextContent('Start launched')
  expect(within(screen.getByRole('region', { name: 'Settings actions' })).getByRole('status')).toHaveTextContent('Start launched')
})

it('keeps manual mode off, saves files only and leaves the battlegroup stopped', async () => {
  state.managed = false
  render(<ServerSettings />)
  const dialog = await editBothAndReview()
  expect(dialog).toHaveTextContent('files only')
  expect(within(dialog).queryByRole('checkbox')).not.toBeInTheDocument()
  fireEvent.click(within(dialog).getByRole('button', { name: 'Save files; leave stopped' }))
  expect(await screen.findByText(/Settings saved to files only/, {}, { timeout: 4000 })).toBeInTheDocument()
  expect(state.events).toEqual(['stop', 'save:official:official draft', 'save:advanced:advanced draft'])
})

it.each([true, false])('uses Docker host availability in fresh apply snapshots (stopped: %s)', async stopped => {
  state.docker = true; state.stopped = stopped
  render(<ServerSettings />)
  const dialog = await editBothAndReview()
  fireEvent.click(within(dialog).getByRole('button', { name: 'Save & start battlegroup' }))
  await waitFor(() => expect(state.events).toEqual([
    ...(stopped ? [] : ['stop']), 'save:official:official draft', 'save:advanced:advanced draft', 'deploy:start',
  ]), { timeout: 4000 })
})

it('blocks Docker settings writes when the actual host is unavailable', async () => {
  state.docker = true; state.stopped = true; state.hostRunning = false
  render(<ServerSettings />)
  const dialog = await editBothAndReview()
  fireEvent.click(within(dialog).getByRole('button', { name: 'Save & start battlegroup' }))
  expect(await screen.findAllByText(/Wait until the battlegroup is running or fully stopped/)).not.toHaveLength(0)
  expect(state.events).toEqual([])
})

it('rejects an outside edit before sending stop or any writes', async () => {
  render(<ServerSettings />)
  const dialog = await editBothAndReview()
  state.outsideEdit = true
  fireEvent.click(within(dialog).getByRole('button', { name: 'Save & start battlegroup' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('Outside edit detected')
  expect(state.events).toEqual([])
  expect(screen.getByLabelText('advanced value')).toHaveValue('advanced draft')
})

it('reports a partial save, preserves the failed draft, and never starts after a write failure', async () => {
  state.fail = 'advanced'
  render(<ServerSettings />)
  const dialog = await editBothAndReview()
  fireEvent.click(within(dialog).getByRole('button', { name: 'Save & start battlegroup' }))
  expect(await screen.findByRole('alert', {}, { timeout: 4000 })).toHaveTextContent('Already saved: official')
  expect(within(screen.getByRole('region', { name: 'Settings actions' })).getByRole('alert')).toHaveTextContent('Already saved: official')
  expect(state.events).toEqual(['stop', 'save:official:official draft', 'save:advanced:advanced draft'])
  expect(screen.getByLabelText('advanced value')).toHaveValue('advanced draft')
})

it('cancels the review without changing files or server state', async () => {
  render(<ServerSettings />)
  const dialog = await editBothAndReview()
  fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }))
  expect(state.events).toEqual([])
  expect(screen.getByLabelText('advanced value')).toHaveValue('advanced draft')
})

it('defaults to deploying and starting an already stopped managed battlegroup', async () => {
  state.stopped = true
  render(<ServerSettings />)
  const dialog = await editBothAndReview()
  expect(within(dialog).getByRole('checkbox')).toBeChecked()
  fireEvent.click(within(dialog).getByRole('button', { name: 'Save & start battlegroup' }))
  await waitFor(() => expect(state.events).toEqual(['save:official:official draft', 'save:advanced:advanced draft', 'deploy:start']))
})

it('leaves a managed battlegroup stopped when the user deliberately unchecks starting', async () => {
  state.stopped = true
  render(<ServerSettings />)
  const dialog = await editBothAndReview()
  expect(within(dialog).getByRole('checkbox')).toBeChecked()
  fireEvent.click(within(dialog).getByRole('checkbox'))
  fireEvent.click(within(dialog).getByRole('button', { name: 'Save files; leave stopped' }))
  await waitFor(() => expect(state.events).toEqual(['save:official:official draft', 'save:advanced:advanced draft']))
  expect(await screen.findByRole('status')).toHaveTextContent('remains stopped')
})

it.each([true, false])('deploys saved timer settings without new drafts (stopped: %s)', async stopped => {
  state.stopped = stopped
  render(<ServerSettings />)
  fireEvent.click(screen.getByRole('button', { name: /Review & Apply/ }))
  const dialog = await screen.findByRole('alertdialog')
  expect(dialog).toHaveTextContent('Apply saved server settings')
  expect(dialog).toHaveTextContent('including changes saved by specialized controls such as the land-claim timer')
  expect(within(dialog).getByRole('checkbox')).toBeChecked()
  fireEvent.click(within(dialog).getByRole('button', { name: 'Apply saved settings & start battlegroup' }))
  await waitFor(() => expect(state.events).toEqual(stopped ? ['deploy:start'] : ['stop', 'deploy:start']), { timeout: 4000 })
  const checks = state.api.mock.calls.filter(([path]) => path === '/api/status/refresh')
  expect(checks.length).toBeGreaterThan(0)
  for (const [, options] of checks) expect(JSON.parse(options.body)).toEqual({ lifecycleOnly: true })
})

function ApplyObserver() {
  const state = useSettingsApplyOperation()
  return <output data-testid="apply-observer">{JSON.stringify(state)}</output>
}

it('finishes the approved saves and restart after navigating away while stop is pending', async () => {
  let releaseStop!: () => void
  const stopped = new Promise<void>(resolve => { releaseStop = resolve })
  const original = state.api.getMockImplementation()!
  state.api.mockImplementation(async (path: string, options?: RequestInit) => {
    if (path.startsWith('/api/commands/run/stop')) await stopped
    return original(path, options)
  })
  const settings = render(<ServerSettings />)
  const dialog = await editBothAndReview()
  fireEvent.click(within(dialog).getByRole('button', { name: 'Save & start battlegroup' }))
  await waitFor(() => expect(state.api).toHaveBeenCalledWith('/api/commands/run/stop', expect.anything()))
  // A later form render must not replace the values the user already approved.
  fireEvent.change(screen.getByLabelText('advanced value'), { target: { value: 'not approved' } })
  settings.unmount()
  render(<ApplyObserver />)
  expect(screen.getByTestId('apply-observer')).toHaveTextContent('"running":true')
  await act(async () => { releaseStop() })
  await waitFor(() => expect(state.events).toEqual(['stop', 'save:official:official draft', 'save:advanced:advanced draft', 'deploy:start']), { timeout: 4000 })
  await waitFor(() => expect(screen.getByTestId('apply-observer')).toHaveTextContent('"running":false'))
  expect(screen.getByTestId('apply-observer')).toHaveTextContent('Start launched')
})

it('keeps the second mounted settings page locked while the original apply continues', async () => {
  let releaseStop!: () => void
  const stopped = new Promise<void>(resolve => { releaseStop = resolve })
  const original = state.api.getMockImplementation()!
  state.api.mockImplementation(async (path: string, options?: RequestInit) => {
    if (path.startsWith('/api/commands/run/stop')) await stopped
    return original(path, options)
  })
  const settings = render(<ServerSettings />)
  const dialog = await editBothAndReview()
  fireEvent.click(within(dialog).getByRole('button', { name: 'Save & start battlegroup' }))
  await waitFor(() => expect(state.api).toHaveBeenCalledWith('/api/commands/run/stop', expect.anything()))
  settings.unmount()
  render(<ServerSettings />)
  expect(screen.getByRole('button', { name: /Applying settings/ })).toBeDisabled()
  await act(async () => { releaseStop() })
  await waitFor(() => expect(state.events).toEqual(['stop', 'save:official:official draft', 'save:advanced:advanced draft', 'deploy:start']), { timeout: 4000 })
})

it('reports a save failure after navigation and does not restart', async () => {
  state.fail = 'advanced'
  let releaseStop!: () => void
  const stopped = new Promise<void>(resolve => { releaseStop = resolve })
  const original = state.api.getMockImplementation()!
  state.api.mockImplementation(async (path: string, options?: RequestInit) => {
    if (path.startsWith('/api/commands/run/stop')) await stopped
    return original(path, options)
  })
  const settings = render(<ServerSettings />)
  const dialog = await editBothAndReview()
  fireEvent.click(within(dialog).getByRole('button', { name: 'Save & start battlegroup' }))
  await waitFor(() => expect(state.api).toHaveBeenCalledWith('/api/commands/run/stop', expect.anything()))
  settings.unmount()
  render(<ApplyObserver />)
  await act(async () => { releaseStop() })
  await waitFor(() => expect(screen.getByTestId('apply-observer')).toHaveTextContent('Already saved: official'), { timeout: 4000 })
  expect(state.events).toEqual(['stop', 'save:official:official draft', 'save:advanced:advanced draft'])
})


it('shows startup, live Landsraad, and player compatibility feedback without stopping Docker maps', async () => {
  vi.stubEnv('VITE_DST_EDITION','docker')
  state.notice = 'Set the task goal to 5500 for 25 Houses in term 12.'
  render(<><SettingsApplyProgress /><ServerSettings initialSection="advanced" /></>)
  fireEvent.click(screen.getByRole('button',{name:'File Tools'}))
  fireEvent.change(screen.getByLabelText('official value'),{target:{value:'live draft'}})
  fireEvent.click(screen.getByRole('button',{name:/Save settings/}))
  await waitFor(()=>expect(state.events).toEqual(['save:official:live draft']))
  expect(screen.queryByRole('alertdialog')).toBeNull()
  const notice = screen.getByText(/^Settings saved\. Startup rules load at the next map start\. Share the matching INI instructions from Player Compatibility\. Set the task goal to 5500 for 25 Houses in term 12\.$/)
  expect(notice.parentElement).toHaveClass('fixed')
  fireEvent.click(screen.getByRole('button',{name:'Dismiss'}))
  expect(notice).not.toBeInTheDocument()
  expect(state.stopped).toBe(false)
  expect(state.api.mock.calls.some(([path])=>String(path).includes('/commands/run/')||String(path).includes('reload-pods'))).toBe(false)
})
