import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { AtlasAvailability } from '../src/pages/docker/AtlasAvailability'

const request = vi.hoisted(() => vi.fn())
vi.mock('../src/api/client', () => ({ api: request }))
afterEach(() => { cleanup(); request.mockReset() })

it('shows cost before setup and switches availability without opening a viewer', async () => {
  request.mockResolvedValueOnce({ available: true, mapsDisabled: false })
    .mockResolvedValueOnce({ mapsDisabled: true }).mockResolvedValueOnce({ mapsDisabled: false })
  render(<AtlasAvailability />)
  expect(screen.getByText(/remote viewers use server CPU/)).toBeTruthy()
  fireEvent.click(await screen.findByText('Disable Maps'))
  fireEvent.click(await screen.findByText('Enable Maps'))
  await screen.findByText('Maps enabled')
  expect(request.mock.calls.map(([url, init]) => [decodeURIComponent(url).split('/').pop(), JSON.parse(init.body)])).toEqual([
    ['session', {}], ['stop', { mapsDisabled: true }], ['start', { mapsDisabled: false }],
  ])
})

it('does not present an unavailable service as enabled', async () => {
  request.mockResolvedValueOnce({ available: false }).mockResolvedValueOnce({ available: true, mapsDisabled: true })
  render(<AtlasAvailability />)
  fireEvent.click(await screen.findByText('Retry map settings'))
  await screen.findByText('Maps disabled')
})

it('explains the cost without making any requests during setup', async () => {
  request.mockResolvedValueOnce({ available: true, mapsDisabled: false })
  render(<AtlasAvailability setup />)
  expect(screen.getByText(/remote viewers use server CPU/)).toBeTruthy()
  expect(request).not.toHaveBeenCalled()
  fireEvent.click(screen.getByText('Manage live maps'))
  await screen.findByText('Disable Maps')
})
