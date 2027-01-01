import { useEffect, useState } from 'react'
import { api } from '../../api/client'

const path = '/api/gameconfig/cross-map-restore'
type CrossMapRestoreState = { available: boolean; supported?: boolean; enabled?: boolean; applied?: boolean; updateAvailable?: boolean; message?: string }

export function CrossMapRestorePanel() {
  const [state, setState] = useState<CrossMapRestoreState>()
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    const controller = new AbortController()
    void api<CrossMapRestoreState>(path, { signal: controller.signal })
      .then(result => { if (!controller.signal.aborted) setState(result) })
      .catch(reason => { if (!controller.signal.aborted) setError(reason instanceof Error ? reason.message : String(reason)) })
    return () => controller.abort()
  }, [])

  async function toggle(enabled: boolean) {
    setSaving(true)
    setError('')
    try {
      setState(await api<CrossMapRestoreState>(path, { method: 'PUT', body: JSON.stringify({ enabled }) }))
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : String(reason))
    } finally {
      setSaving(false)
    }
  }

  const drifted = state?.enabled === true && !state.applied
  const status = saving ? 'Saving…' : !state ? error ? '' : 'Checking cross-map restoration…'
    : !state.available ? state.message ?? 'Start the game database to change this setting.'
    : drifted ? 'The game changed the backup lookups. Review the database before changing this setting.'
    : !state.supported ? 'This world has unsupported or already modified backup lookups.'
    : state.updateAvailable ? 'An update is available for restores across additional map partitions.'
    : state.applied ? 'Cross-map restoration enabled.' : 'Cross-map restoration disabled.'

  return <div className="mt-4 border-t border-border pt-3">
    <label className="flex items-center gap-2 text-sm">
      <input type="checkbox" className="accent-ibad" checked={state?.enabled === true}
        disabled={!state?.available || !state.supported || drifted || saving}
        onChange={event => void toggle(event.target.checked)} />
      Allow cross-map base restoration
    </label>
    <p>Restore backups on your current allowed map in the same battlegroup. Log out all players before changing this setting.</p>
    {status && <p role="status">{status}</p>}
    {state?.updateAvailable && state.supported && !drifted && (
      <button type="button" className="btn-secondary mt-2" disabled={saving} onClick={() => void toggle(true)}>
        Update cross-map restoration
      </button>
    )}
    {error && <p role="alert" className="text-danger">{error}</p>}
  </div>
}
