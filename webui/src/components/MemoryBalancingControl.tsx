import { useEffect, useState } from 'react'
import { api } from '../api/client'
import { MemorySwapControl } from './MemorySwapControl'

type Policy = { enabled: boolean, startup: 'parallel' | 'cascading' }

export function MemoryBalancingControl() {
  const [policy, setPolicy] = useState<Policy>()
  const enabled = policy?.enabled
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  useEffect(() => {
    let cancelled = false
    api<Policy>('/api/docker/memory-balancing').then(value => {
      if (!cancelled) setPolicy(value)
    }).catch(e => { if (!cancelled) setError(e instanceof Error ? e.message : 'Memory balancing could not be read.') })
    return () => { cancelled = true }
  }, [])
  async function change(update: Pick<Policy, "enabled"> | Pick<Policy, "startup">) {
    if (!policy) return
    setBusy(true);setError('')
    try {
      const saved = await api<Policy>('/api/docker/memory-balancing', { method: 'PUT', body: JSON.stringify(update) })
      setPolicy(saved)
    } catch (e) { setError(e instanceof Error ? e.message : 'Memory balancing could not be saved.') }
    finally { setBusy(false) }
  }
  return <div className="mt-3 border-t border-border/40 pt-3">
    <button type="button" role="switch" aria-checked={enabled === true} aria-label="Memory balancing" disabled={!policy || busy} onClick={() => { void change({ enabled: !enabled }) }} className="btn-secondary min-h-10">
      Memory balancing: {!policy ? 'Loading…' : enabled ? 'On' : 'Off'}
    </button>
    <p className="mt-2 text-xs text-text-dim">{enabled === false ? 'Classic DST behavior: the usual map startup and Warm controls decide which maps stay loaded.' : 'Empty on-demand maps can unload to free RAM. Entering a cold map takes longer; Warm keeps a chosen map ready.'}</p>
    <label className="mt-3 flex flex-wrap items-center gap-3">Map startup
      <select className="input" disabled={!policy?.startup || busy} value={policy?.startup ?? ''}
        onChange={e => void change({ startup: e.target.value as Policy['startup'] })}>
        {!policy?.startup && <option value="">Unavailable</option>}
        <option value="parallel">Parallel</option>
        <option value="cascading">Cascading</option>
      </select>
    </label>
    {policy?.startup && <p className="mt-2 text-xs text-text-muted">{policy.startup === 'parallel'
      ? 'Maps load together if enough memory is available for the whole group.'
      : 'Each map waits for the previous map to be ready. Overmap starts first, then Hagga, with Deep Desert last.'} Applies on the next battlegroup start. Maps shut down together.</p>}
    {error && <p role="alert" className="mt-2 text-xs text-danger">{error}</p>}
    <MemorySwapControl />
  </div>
}
