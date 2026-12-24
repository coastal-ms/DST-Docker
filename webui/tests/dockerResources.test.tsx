import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import DockerResourcesCard from '../src/pages/docker/DockerResourcesCard'

const request = vi.hoisted(() => vi.fn())
vi.mock('../src/api/client', () => ({ api: request }))
const snapshot = {
  memoryGiB: 24, cpuCount: 8, serviceReserveGiB: 2, reservedMemoryGiB: 0, reservedCpus: 0,
  host: { memoryBytes: 32 * 1024 ** 3, availableBytes: 30 * 1024 ** 3, cpus: 8 },
  worldRunning: false, pending: false,
  maps: [{ map: 'Survival_1', memoryGiB: 12, cpus: null, initialInstances: 1 }],
}
beforeEach(() => { localStorage.clear(); request.mockResolvedValue(structuredClone(snapshot)) })
afterEach(() => { cleanup(); vi.clearAllMocks() })

it('saves per-map RAM with shared CPU and no editable total CPU budget', async () => {
  render(<DockerResourcesCard />)
  expect(screen.getByText('Loading resources...')).toBeInTheDocument()
  await screen.findByLabelText('Survival_1 RAM')
  expect(screen.queryByLabelText('Game CPU budget')).not.toBeInTheDocument()
  expect(screen.getByLabelText('Server RAM budget (GiB)')).toHaveValue(24)
  expect(screen.queryByLabelText('Survival_1 CPUs')).not.toBeInTheDocument()
  fireEvent.change(screen.getByLabelText('Survival_1 RAM'), { target: { value: '14' } })
  fireEvent.click(screen.getByRole('button', { name: 'Save allocations' }))
  expect(screen.getByRole('button', { name: 'Saving...' })).toBeDisabled()
  await waitFor(() => expect(request).toHaveBeenCalledWith('/api/docker/resources', expect.objectContaining({ method: 'PUT' })))
  const options = request.mock.calls.find(call => call[1]?.method === 'PUT')![1]
  expect(JSON.parse(options.body)).toMatchObject({ memoryGiB: 24, maps: [{ map: 'Survival_1', memoryGiB: 14, cpus: null }] })
  expect(JSON.parse(options.body)).not.toHaveProperty('cpuCount')
})

it('lets users opt into a per-map CPU cap and clear it back to shared', async () => {
  render(<DockerResourcesCard />)
  await screen.findByLabelText('Survival_1 RAM')
  fireEvent.click(screen.getByLabelText('Show optional per-map CPU limits'))
  expect(screen.getByRole('columnheader', { name: 'CPU limit (leave blank to share all CPUs)' })).toBeInTheDocument()
  fireEvent.change(screen.getByLabelText('Survival_1 CPUs'), { target: { value: '2' } })
  fireEvent.change(screen.getByLabelText('Survival_1 CPUs'), { target: { value: '' } })
  fireEvent.click(screen.getByRole('button', { name: 'Save allocations' }))
  await waitFor(() => expect(request).toHaveBeenCalledWith('/api/docker/resources', expect.objectContaining({ method: 'PUT' })))
  expect(JSON.parse(request.mock.calls.find(call => call[1]?.method === 'PUT')![1].body).maps[0].cpus).toBeNull()
})

it('applies explicit RAM and CPU allocations while the world is running', async () => {
  request.mockResolvedValue({ ...snapshot, worldRunning: true })
  render(<DockerResourcesCard />)
  await screen.findByLabelText('Survival_1 RAM')
  expect(screen.getByLabelText('Survival_1 RAM')).toBeEnabled()
  fireEvent.change(screen.getByLabelText('Survival_1 RAM'),{target:{value:'10'}})
  fireEvent.click(screen.getByLabelText('Show optional per-map CPU limits'))
  fireEvent.change(screen.getByLabelText('Survival_1 CPUs'),{target:{value:'2'}})
  fireEvent.click(screen.getByRole('button',{name:'Save allocations'}))
  await screen.findByText('Resource allocations applied.')
  expect(JSON.parse(request.mock.calls.find(call=>call[1]?.method==='PUT')![1].body).maps[0]).toMatchObject({memoryGiB:10,cpus:2})
  expect(screen.queryByText(/Stop the battlegroup/)).toBeNull()
})

it('retains the draft and displays rejected changes without claiming success', async () => {
  request.mockImplementation(async (_path, options) => { if (options) throw new Error('Allocation exceeds the host budget.'); return structuredClone(snapshot) })
  render(<DockerResourcesCard />)
  await screen.findByLabelText('Survival_1 RAM')
  fireEvent.change(screen.getByLabelText('Survival_1 RAM'), { target: { value: '14' } })
  fireEvent.click(screen.getByRole('button', { name: 'Save allocations' }))
  await screen.findByRole('alert')
  expect(screen.getByRole('alert').parentElement).toHaveAttribute('aria-label','Resource allocation save controls')
  expect(screen.getByLabelText('Survival_1 RAM')).toHaveValue(14)
  expect(screen.queryByText(/saved and verified/)).not.toBeInTheDocument()
})

it('lets a dynamic host use automatic allocation or a fixed budget above its current assigned RAM', async () => {
  request.mockResolvedValue({ ...snapshot, memoryGiB: 30, configuredMemoryGiB: null, memoryBalancingEnabled: true })
  render(<DockerResourcesCard />)
  const automatic = await screen.findByRole('checkbox', { name: /Automatic.*follow Docker host memory/ })
  expect(automatic).toBeChecked()
  fireEvent.click(automatic)
  fireEvent.change(screen.getByLabelText('Server RAM budget (GiB)'), { target: { value: '38' } })
  fireEvent.click(screen.getByRole('button', { name: 'Save allocations' }))
  await waitFor(() => expect(request.mock.calls.filter(call => call[1]?.method === 'PUT')).toHaveLength(1))
  expect(JSON.parse(request.mock.calls.find(call => call[1]?.method === 'PUT')![1].body).memoryGiB).toBe(38)
  await waitFor(() => expect(automatic).toBeChecked())
  fireEvent.click(screen.getByRole('button', { name: 'Save allocations' }))
  await waitFor(() => expect(request.mock.calls.filter(call => call[1]?.method === 'PUT')).toHaveLength(2))
  expect(JSON.parse(request.mock.calls.filter(call => call[1]?.method === 'PUT')[1][1].body).memoryGiB).toBeNull()
})
