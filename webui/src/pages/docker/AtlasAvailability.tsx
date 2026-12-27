import { useEffect, useState } from 'react'
import { api } from '../../api/client'

type Status = { available: boolean; mapsDisabled?: boolean }

export function AtlasAvailability({ setup = false }: { setup?: boolean }) {
  const [expanded, setExpanded] = useState(!setup)
  const [disabled, setDisabled] = useState<boolean | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(false)

  async function read(signal?: AbortSignal) {
    setError(false)
    try {
      const status = await api<Status>('/api/v1/maps/atlas/session', {
        method: 'POST', body: '{}', signal,
      })
      if (signal?.aborted) return
      if (!status.available || typeof status.mapsDisabled !== 'boolean') throw new Error()
      setDisabled(status.mapsDisabled)
    } catch {
      if (!signal?.aborted) setError(true)
    }
  }
  useEffect(() => {
    if (!expanded) return
    const controller = new AbortController()
    void read(controller.signal)
    return () => controller.abort()
  }, [expanded])

  async function toggle() {
    if (disabled === null || busy) return
    setBusy(true)
    setError(false)
    try {
      const path = disabled ? '/live/start' : '/live/stop'
      const result = await api<Status>('/api/v1/maps/atlas/resource?path=' + encodeURIComponent(path), {
        method: 'POST', body: JSON.stringify({ mapsDisabled: !disabled }),
      })
      if (result.mapsDisabled !== !disabled) throw new Error()
      setDisabled(result.mapsDisabled)
    } catch {
      setError(true)
    } finally {
      setBusy(false)
    }
  }

  return <section className="card p-4 space-y-2" aria-label="Live map settings">
    <h3 className="font-semibold">Live maps</h3>
    <p className="text-sm">Atlas collects live positions even with no viewers. Local and remote viewers use server CPU for additional layers. Docker limits the collector and map readers together to under 5% of host CPU. Game servers and portal traffic use additional CPU.</p>
    <p className="text-sm">Disable Maps stops collection for everyone, including remote viewers. The last snapshot stays available. Your game servers keep running.</p>
    {!expanded ? <button className="btn-secondary" type="button" onClick={() => setExpanded(true)}>Manage live maps</button> : <>
    <div role="status" className="text-sm">
      {error ? 'Could not confirm map settings. Retry to check the current state.' :
        disabled === null ? 'Checking map settings…' : disabled ? 'Maps disabled' : 'Maps enabled'}
    </div>
    {error ? <button type="button" className="btn-secondary" onClick={() => void read()}>Retry map settings</button> :
      disabled !== null && <button type="button" disabled={busy} className="btn-secondary" onClick={() => void toggle()}>
        {busy ? 'Saving…' : disabled ? 'Enable Maps' : 'Disable Maps'}
      </button>}
    </>}
  </section>
}
