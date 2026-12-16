import { useEffect, useRef, useState, type FormEvent } from 'react'
import { api } from '../../api/client'

export type DirectorSettings = {
  fields: { key: string; label: string; kind: 'policy' | 'boolean' | 'seconds' }[]
  policies: { value: string; label: string }[]
  values: Record<string, string>
  revision: string
  restartRequired: boolean
}

const endpoint = '/api/docker/director-settings'

export function DockerDirectorSettings({ initial, onClose }: {
  initial: DirectorSettings; onClose: () => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [settings, setSettings] = useState(initial)
  const [values, setValues] = useState(initial.values)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [saved, setSaved] = useState(false)

  useEffect(() => {
    dialog.current?.showModal()
  }, [])

  function reset(next: DirectorSettings) {
    setSettings(next)
    setValues(next.values)
  }

  async function save(event: FormEvent) {
    event.preventDefault()
    setError('')
    setSaved(false)
    setSaving(true)
    try {
      const changes = Object.fromEntries(Object.entries(values)
        .filter(([key, value]) => value !== settings.values[key]))
      if (!Object.keys(changes).length) return
      reset(await api<DirectorSettings>(endpoint, {
        method: 'PUT', body: JSON.stringify({ revision: settings.revision, changes }),
      }))
      setSaved(true)
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause))
    } finally {
      setSaving(false)
    }
  }

  async function reload() {
    setError('')
    setSaved(false)
    setSaving(true)
    try {
      reset(await api<DirectorSettings>(endpoint))
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause))
    } finally {
      setSaving(false)
    }
  }

  function change(key: string, value: string) {
    setSaved(false)
    setValues(current => ({ ...current, [key]: value }))
  }

  const dirty = settings.fields.some(({ key }) => values[key] !== settings.values[key])

  return (
    <dialog ref={dialog} aria-labelledby="docker-director-title" onClose={onClose}
      className="m-auto max-h-[85dvh] w-[calc(100%-2rem)] max-w-2xl overflow-y-auto rounded-xl border border-border bg-surface p-5 text-text shadow-xl backdrop:bg-black/70">
      <form onSubmit={save} className="space-y-4">
        <h2 id="docker-director-title" className="text-lg font-semibold">
          Edit Transfer Rules
        </h2>
        <p className="text-sm text-text-muted">
          Saved settings take effect the next time the battlegroup starts.
        </p>
        <div className="grid gap-3 sm:grid-cols-2">
          {settings.fields.map(({ key, label, kind }) => (
            <label key={key} className="block space-y-1 text-sm">
              {kind === 'boolean' ? (
                <span className="flex items-center gap-2">
                  <input type="checkbox" checked={values[key] === 'true'} disabled={saving}
                    onChange={event => change(key, String(event.target.checked))} />
                  {label}
                </span>
              ) : <>
                <span>{label}</span>
                {kind === 'policy' ? (
                  <select className="input w-full" value={values[key]} disabled={saving}
                    onChange={event => change(key, event.target.value)}>
                    {settings.policies.map(({ value, label: name }) =>
                      <option key={value} value={value}>{name} ({value})</option>)}
                  </select>
                ) : (
                  <input type="number" className="input w-full" min={1} max={2147483647} step={1}
                    value={values[key]} disabled={saving} required
                    onChange={event => change(key, event.target.value)} />
                )}
              </>}
            </label>
          ))}
        </div>
        {error && <p role="alert" className="text-sm text-danger">{error}</p>}
        {settings.restartRequired && <p role="status" className="text-sm text-warning">Saved. Start or restart the battlegroup to apply.</p>}
        {saved && !settings.restartRequired && <p role="status" className="text-sm text-success">Transfer rules saved.</p>}
        <div className="flex flex-wrap justify-end gap-2">
          <button type="button" className="btn-secondary" disabled={saving} onClick={() => dialog.current?.close()}>Close</button>
          {error && <button type="button" className="btn-secondary" disabled={saving} onClick={() => void reload()}>Reload settings</button>}
          <button type="submit" className="btn-primary" disabled={saving || !dirty}>{saving ? 'Working…' : 'Save settings'}</button>
        </div>
      </form>
    </dialog>
  )
}
