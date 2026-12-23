import { useEffect, useState } from 'react'
import { api } from '../../api/client'
import { ConfirmationModal } from '../../components/ConfirmationModal'
import { usePortalAccess } from '../../auth/portalAccess'
import { isLocalViewer } from '../../util/viewer'

export function StartupSettingsSync({ onBusyChange }: { onBusyChange?: (busy: boolean) => void }) {
  const dockerEdition = import.meta.env.VITE_DST_EDITION === 'docker'
  const { canAccessOwnerSurfaces } = usePortalAccess()
  const canChange = dockerEdition ? canAccessOwnerSurfaces : isLocalViewer()
  const [enabled, setEnabled] = useState(true)
  const [applied, setApplied] = useState(true)
  const [cleanupPending, setCleanupPending] = useState(false)
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [confirmDisable, setConfirmDisable] = useState(false)
  const [confirmEnable, setConfirmEnable] = useState(false)
  const [message, setMessage] = useState('')
  const checked = enabled && (!dockerEdition || applied)
  useEffect(() => {
    let cancelled = false
    void api<{ enabled: boolean; injectionsApplied?: boolean; cleanupPending?: boolean }>('/api/gameconfig/retail-startup-sync')
      .then(result => { if (!cancelled) { setEnabled(result.enabled); setApplied(result.injectionsApplied ?? result.enabled); setCleanupPending(result.cleanupPending ?? false) } })
      .catch(e => { if (!cancelled) setError(e instanceof Error ? e.message : String(e)) })
      .finally(() => { if (!cancelled) setLoading(false) })
    return () => { cancelled = true }
  }, [])
  const save = async (next: boolean) => {
    setSaving(true); setError(''); setMessage(''); onBusyChange?.(true)
    try {
      const result = await api<{ enabled: boolean; injectionsApplied?: boolean; cleanupPending?: boolean; cleanupError?: string; restartStarted?: boolean }>('/api/gameconfig/retail-startup-sync', {
        method: 'PUT', body: JSON.stringify(dockerEdition && next ? { enabled: true, restartConfirmed: true } : { enabled: next }),
      })
      setEnabled(result.enabled)
      setApplied(result.injectionsApplied ?? false)
      setCleanupPending(result.cleanupPending ?? false)
      if (result.cleanupError) setError(result.cleanupError)
      if (dockerEdition && next) setMessage(result.restartStarted
        ? 'DST management enabled. The battlegroup is restarting.'
        : 'DST management enabled. Saved settings will load the next time the battlegroup starts.')
    } catch (e) { setError(e instanceof Error ? e.message : String(e)) }
    finally { setSaving(false); onBusyChange?.(false) }
  }
  return <div className="rounded-lg border border-border bg-surface p-4">
    <label className="flex items-center gap-2 text-sm">
      <input type="checkbox" checked={checked} disabled={loading || saving || !canChange} onChange={e => {
        if (e.target.checked) {
          if (dockerEdition) setConfirmEnable(true)
          else void save(true)
        } else if (dockerEdition) void save(false)
        else setConfirmDisable(true)
      }} />
      Let DST manage server configuration
    </label>
    <p className="mt-2 text-xs text-text-muted">When off, DST keeps your INI values and saves file edits without managing server startup. {dockerEdition && 'Turning management on restarts a running battlegroup so maps load your saved settings.'}</p>
    {!canChange && <p className="mt-2 text-xs text-text-muted">{dockerEdition ? 'Only the Owner can change configuration management.' : 'Change management mode from DST on the host PC.'}</p>}
    {!enabled && <p role="note" className="mt-2 text-xs text-warning">You assume responsibility for manual configuration changes and their effects. DST cannot guarantee compatibility or accept responsibility for resulting problems. Configuration-related support may require reproducing the issue with DST management enabled.</p>}
    {cleanupPending && <p role="status" className="mt-2 text-xs text-warning">Server unavailable: {dockerEdition ? 'startup settings' : 'YAML'} cleanup is pending and will run before its next DST start. INIs remain untouched.</p>}
    {enabled && !applied && <p role="status" className="mt-2 text-xs text-text-muted">{dockerEdition
      ? 'Turn on management here to finish applying your saved settings.'
      : 'Use Review & Apply in Server Settings to restore DST injections. Until then, saves write INIs only.'}</p>}
    {message && <p role="status" className="mt-2 text-xs text-text-muted">{message}</p>}
    {confirmEnable && <ConfirmationModal
      title="Enable DST management and restart the server?"
      description="Turning this on applies your saved settings and restarts a running battlegroup. Connected players will be disconnected. If the battlegroup is stopped, the settings will load on its next start. Do you want to continue?"
      confirmLabel="Continue"
      onCancel={() => setConfirmEnable(false)}
      onConfirm={() => { setConfirmEnable(false); void save(true) }}
    />}
    {error && <p role="alert" className="mt-2 text-sm text-danger">{error}</p>}
    {confirmDisable && <ConfirmationModal title="Disable DST configuration management?" description={`This removes DST settings injections from ${dockerEdition ? 'server startup settings' : 'YAML'} and leaves all INI blocks and values intact. You assume responsibility for manual changes and resulting problems. Re-enabling requires Review & Apply in Server Settings to restore injections.`} confirmLabel="Disable management" onCancel={() => setConfirmDisable(false)} onConfirm={() => { setConfirmDisable(false); void save(false) }} />}
  </div>
}
