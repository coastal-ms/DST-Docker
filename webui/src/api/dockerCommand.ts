import { api, ApiError, authenticatedApiNavigation } from './client'
import type { CommandsResponse } from './types'

export type DockerServerOperation = NonNullable<CommandsResponse['state']['operation']>

export async function startDockerServerUpdate(name: 'update' | 'update-with-tanks', force: boolean): Promise<DockerServerOperation | null> {
  const requestId = Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, '0')).join('')
  try {
    const result = await api<{ operationId: string }>('/api/commands/run/' + name + (force ? '?force=true' : ''), {
      method: 'POST', body: JSON.stringify({ requestId }),
    }, { reconnectOnNetworkError: false })
    if (!/^[a-f0-9]{32}$/.test(result.operationId)) throw new Error('Missing update operation ID')
    return { id: result.operationId, action: 'updates.apply', phase: 'running', requestId }
  } catch (error) {
    if (error instanceof ApiError && error.status !== 409 && ![502, 503, 504].includes(error.status)) throw error
    const busy = error instanceof ApiError && error.status === 409
    const deadline = Date.now() + 35_000
    do {
      let operation: DockerServerOperation | undefined
      try {
        const current = await api<CommandsResponse>('/api/commands', {
          signal: AbortSignal.timeout(2500),
        }, { reconnectOnNetworkError: false })
        operation = current.state.operation
      } catch { /* A temporarily unavailable status check cannot reject the update. */ }
      if (operation?.action.startsWith('updates.')
        && (operation.requestId === requestId || (busy && operation.phase === 'running'))) return operation
      if (busy) throw error
      if (Date.now() < deadline) await new Promise(resolve => window.setTimeout(resolve, 1000))
    } while (Date.now() < deadline)
    return null
  }
}

type Operation = { id: string; phase: string; error?: string; result?: { downloadId?: string; complete?: boolean } }

/** Follow the persisted operation identity; never replay an expired request. */
export async function completeDockerCommand(operationId: string): Promise<{ downloaded: boolean; complete: boolean }> {
  const deadline = Date.now() + 10 * 60 * 1000
  while (Date.now() < deadline) {
    await new Promise(resolve => window.setTimeout(resolve, 2000))
    const current = await api<{ state: { operation?: Operation } }>('/api/commands')
    const operation = current.state.operation
    if (operation?.id !== operationId) throw new Error('The server operation changed. Refresh server status.')
    if (operation.phase === 'failed' || operation.phase === 'interrupted') throw new Error(operation.error || 'Server operation failed.')
    if (operation.phase === 'completed') {
      const id = operation.result?.downloadId
      if (id) {
        if (!/^[a-f0-9]{32}$/.test(id)) throw new Error('The log download identity is invalid. Export it again.')
        const anchor = document.createElement('a')
        anchor.href = authenticatedApiNavigation(`/api/docker/log-exports/${id}`)
        anchor.download = 'DST-logs.zip'
        document.body.appendChild(anchor);anchor.click();anchor.remove()
      }
      return { downloaded: !!id, complete: operation.result?.complete !== false }
    }
  }
  throw new Error('The server operation is still running. Check server status.')
}
