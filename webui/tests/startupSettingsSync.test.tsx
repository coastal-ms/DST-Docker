import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { StartupSettingsSync } from '../src/pages/gameconfig/StartupSettingsSync'

const request = vi.hoisted(() => vi.fn())
const viewer = vi.hoisted(() => ({ local: true, owner: true }))
vi.mock('../src/api/client', () => ({ api: request }))
vi.mock('../src/auth/portalAccess', () => ({ usePortalAccess: () => ({ canAccessOwnerSurfaces: viewer.owner }) }))
vi.mock('../src/util/viewer', () => ({ isLocalViewer: () => viewer.local }))
afterEach(() => { cleanup(); vi.resetAllMocks(); viewer.local = true; viewer.owner = true; vi.unstubAllEnvs() })

it('shows remote owners the saved mode without allowing a remote preference write', async () => {
  viewer.local = false
  request.mockResolvedValueOnce({ enabled: false })
  render(<StartupSettingsSync />)
  await screen.findByText('Change management mode from DST on the host PC.')
  expect(screen.getByRole('checkbox')).toBeDisabled()
  expect(request).toHaveBeenCalledExactlyOnceWith('/api/gameconfig/retail-startup-sync')
})

it('cancels opt-out without changing the checkbox or writing configuration', async () => {
  request.mockResolvedValueOnce({enabled:true})
  render(<StartupSettingsSync />)
  const toggle = screen.getByRole('checkbox')
  await waitFor(() => expect(toggle).toBeEnabled())
  fireEvent.click(toggle)
  fireEvent.click(screen.getByRole('button', {name:'Cancel'}))
  expect(toggle).toBeChecked()
  expect(request).toHaveBeenCalledTimes(1)
})

it('defaults to DST management and shows the responsibility notice after opt-out', async () => {
  request.mockResolvedValueOnce({ enabled: true }).mockResolvedValueOnce({ enabled: false })
  const busy = vi.fn()
  render(<StartupSettingsSync onBusyChange={busy} />)
  const toggle = screen.getByRole('checkbox', { name: 'Let DST manage server configuration' })
  await waitFor(() => expect(toggle).toBeEnabled())
  expect(toggle).toBeChecked()
  fireEvent.click(toggle)
  expect(screen.getByRole('alertdialog')).toBeInTheDocument()
  expect(request).toHaveBeenCalledTimes(1)
  expect(toggle).toBeChecked()
  fireEvent.click(screen.getByRole('button', { name: 'Disable management' }))
  await waitFor(() => expect(toggle).not.toBeChecked())
  expect(screen.getByRole('note')).toHaveTextContent('You assume responsibility')
  expect(screen.getByText(/keeps your INI values and saves file edits without managing server startup/)).toBeInTheDocument()
  expect(request).toHaveBeenLastCalledWith('/api/gameconfig/retail-startup-sync', { method: 'PUT', body: JSON.stringify({ enabled: false }) })
  expect(busy.mock.calls).toEqual([[true], [false]])
  expect(request.mock.calls.every(([path]) => path === '/api/gameconfig/retail-startup-sync')).toBe(true)
})

it('loads the saved disabled preference and lets the user turn synchronization back on', async () => {
  request.mockResolvedValueOnce({ enabled: false }).mockResolvedValueOnce({ enabled: true })
  render(<StartupSettingsSync />)
  const toggle = screen.getByRole('checkbox')
  await waitFor(() => expect(toggle).toBeEnabled())
  expect(toggle).not.toBeChecked()
  fireEvent.click(toggle)
  await waitFor(() => expect(toggle).toBeChecked())
  expect(screen.getByRole('status')).toHaveTextContent('Use Review & Apply')
  expect(request).toHaveBeenLastCalledWith('/api/gameconfig/retail-startup-sync', { method: 'PUT', body: JSON.stringify({ enabled: true }) })
})

it('keeps the confirmed preference when saving fails', async () => {
  request.mockResolvedValueOnce({ enabled: true }).mockRejectedValueOnce(new Error('Save failed'))
  render(<StartupSettingsSync />)
  const toggle = screen.getByRole('checkbox')
  await waitFor(() => expect(toggle).toBeEnabled())
  fireEvent.click(toggle)
  fireEvent.click(screen.getByRole('button', { name: 'Disable management' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('Save failed')
  expect(toggle).toBeChecked()
})


it('allows the Docker Owner to manage startup settings over the server IP', async () => {
  vi.stubEnv('VITE_DST_EDITION', 'docker')
  viewer.local = false
  request.mockResolvedValueOnce({ enabled: true }).mockResolvedValueOnce({ enabled: false }).mockResolvedValueOnce({ enabled: true, injectionsApplied: true, restartStarted: true })
  render(<StartupSettingsSync />)
  const toggle = screen.getByRole('checkbox')
  await waitFor(() => expect(toggle).toBeEnabled())
  fireEvent.click(toggle)
  expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
  await waitFor(() => expect(toggle).not.toBeChecked())
  fireEvent.click(toggle)
  expect(screen.getByRole('alertdialog')).toHaveTextContent('restarts a running battlegroup')
  expect(request).toHaveBeenCalledTimes(2)
  fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))
  expect(toggle).not.toBeChecked()
  expect(request).toHaveBeenCalledTimes(2)
  fireEvent.click(toggle)
  fireEvent.click(screen.getByRole('button', { name: 'Continue' }))
  await waitFor(() => expect(toggle).toBeChecked())
  expect(screen.getByRole('status')).toHaveTextContent('The battlegroup is restarting.')
  expect(request).toHaveBeenCalledTimes(3)
  expect(request).toHaveBeenLastCalledWith('/api/gameconfig/retail-startup-sync', {
    method: 'PUT', body: JSON.stringify({ enabled: true, restartConfirmed: true }),
  })
})

it.each([true, false])('keeps Docker Admin management disabled with local viewer %s', async local => {
  vi.stubEnv('VITE_DST_EDITION', 'docker')
  viewer.local = local
  viewer.owner = false
  request.mockResolvedValueOnce({ enabled: true })
  render(<StartupSettingsSync />)
  await screen.findByText('Only the Owner can change configuration management.')
  expect(screen.getByRole('checkbox')).toBeDisabled()
  expect(request).toHaveBeenCalledTimes(1)
})
