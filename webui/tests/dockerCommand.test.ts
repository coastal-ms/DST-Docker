import { afterEach, expect, it, vi } from 'vitest'
import { completeDockerCommand, startDockerServerUpdate } from '../src/api/dockerCommand'

const request = vi.hoisted(() => ({ api: vi.fn(), navigation: vi.fn((path: string) => path + '?t=fixture') }))
vi.mock('../src/api/client', () => ({
  api: request.api,
  authenticatedApiNavigation: request.navigation,
  ApiError: class extends Error {
    constructor(public status: number, message: string) { super(message) }
  },
}))
afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks(); request.api.mockReset(); request.navigation.mockClear() })

it('downloads only the completed correlated archive and reports partial collection', async () => {
  vi.useFakeTimers()
  request.api.mockResolvedValue({ state: { operation: { id: 'own', phase: 'completed', result: { downloadId: 'a'.repeat(32), complete: false } } } })
  const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
  const pending = completeDockerCommand('own')
  await vi.advanceTimersByTimeAsync(2000)
  await expect(pending).resolves.toEqual({ downloaded: true, complete: false })
  expect(request.navigation).toHaveBeenCalledWith('/api/docker/log-exports/' + 'a'.repeat(32))
  expect(click).toHaveBeenCalledTimes(1)
  expect(document.querySelector('a[download]')).toBeNull()
})

it('rejects changed operations and never downloads an unrelated result', async () => {
  vi.useFakeTimers()
  request.api.mockResolvedValue({ state: { operation: { id: 'different', phase: 'completed', result: { downloadId: 'a'.repeat(32) } } } })
  const pending = expect(completeDockerCommand('own')).rejects.toThrow('operation changed')
  await vi.advanceTimersByTimeAsync(2000)
  await pending
  expect(request.navigation).not.toHaveBeenCalled()
})

it('rejects failed collection without issuing a download or replaying the export', async () => {
  vi.useFakeTimers()
  request.api.mockResolvedValue({ state: { operation: { id: 'own', phase: 'failed', error: 'Logs unavailable' } } })
  const pending = expect(completeDockerCommand('own')).rejects.toThrow('Logs unavailable')
  await vi.advanceTimersByTimeAsync(2000)
  await pending
  expect(request.api).toHaveBeenCalledTimes(1)
  expect(request.navigation).not.toHaveBeenCalled()
})

it('follows only the matching update when the launch response is lost', async () => {
  vi.useFakeTimers()
  let requestId: string
  request.api.mockImplementationOnce(async (_, options: RequestInit) => {
    requestId = JSON.parse(String(options.body)).requestId
    throw new TypeError('Connection closed')
  }).mockResolvedValueOnce({ state: { operation: { id: 'old', action: 'updates.apply', phase: 'completed', requestId: 'old' } } })
    .mockImplementationOnce(async () => ({
      state: { operation: { id: 'new', action: 'updates.apply', phase: 'running', requestId } },
    }))
  const pending = startDockerServerUpdate('update', true)
  await vi.advanceTimersByTimeAsync(1000)
  await expect(pending).resolves.toMatchObject({ id: 'new', phase: 'running', requestId: requestId! })
  expect(request.api.mock.calls.filter(([, options]) => options?.method === 'POST')).toHaveLength(1)
  expect(request.api.mock.calls.every(call => call[2].reconnectOnNetworkError === false)).toBe(true)
})
