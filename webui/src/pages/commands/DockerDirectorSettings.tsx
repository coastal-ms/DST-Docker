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

function asIni(settings: DirectorSettings) {
  return ['[Battlegroup]', ...settings.fields.map(({ key }) => `${key}=${settings.values[key]}`), ''].join('\n')
}

function fromIni(raw: string, settings: DirectorSettings) {
  const allowed = new Map(settings.fields.map(({key}) => [key.toLowerCase(), key]))
  const values: Record<string, string> = {}
  let inBattlegroup = false
  for (const line of raw.split(/\r?\n/)) {
    const text = line.split(/[;#]/, 1)[0].trim()
    if (!text) continue
    if (/^\[\s*battlegroup\s*\]$/i.test(text) && !inBattlegroup) {
      inBattlegroup = true
      continue
    }
    const match = /^([a-zA-Z0-9_]+)\s*=\s*([^=]+)$/.exec(text)
    const key = match && allowed.get(match[1].toLowerCase())
    if (!inBattlegroup || !key || Object.hasOwn(values, key)) {
      throw new Error('Enter each listed setting once under [Battlegroup].')
    }
    values[key] = match[2].trim()
  }
  if (!inBattlegroup) throw new Error('Keep the [Battlegroup] heading.')
  return values
}

export function DockerDirectorSettings({ initial, advanced, onClose }: {
  initial: DirectorSettings; advanced: boolean; onClose: () => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [settings, setSettings] = useState(initial)
  const [values, setValues] = useState(initial.values)
  const [raw, setRaw] = useState(() => asIni(initial))
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [saved, setSaved] = useState(false)

  useEffect(() => {
    dialog.current?.showModal()
  }, [])

  function reset(next: DirectorSettings) {
    setSettings(next)
    setValues(next.values)
    setRaw(asIni(next))
  }

  async function save(event: FormEvent) {
    event.preventDefault()
    setError('')
    setSaved(false)
    setSaving(true)
    try {
      const valuesToSave = advanced ? fromIni(raw, settings) : values
      const changes = Object.fromEntries(Object.entries(valuesToSave)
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

  const dirty = advanced ? raw !== asIni(settings) :
    settings.fields.some(({ key }) => values[key] !== settings.values[key])

  return (
    <dialog ref={dialog} aria-labelledby="docker-director-title" onClose={onClose}
      className="m-auto max-h-[85dvh] w-[calc(100%-2rem)] max-w-2xl overflow-y-auto rounded-xl border border-border bg-surface p-5 text-text shadow-xl backdrop:bg-black/70">
      <form onSubmit={save} className="space-y-4">
        <h2 id="docker-director-title" className="text-lg font-semibold">
          {advanced ? 'Edit Director INI' : 'Edit character transfer settings'}
        </h2>
        <p className="text-sm text-text-muted">
          Saved settings take effect the next time the battlegroup starts.
        </p>
        {advanced ? (
          <label className="block space-y-1 text-sm">
            <span>Character transfer settings</span>
            <textarea className="input w-full font-mono" rows={12} value={raw} disabled={saving}
              onChange={event => { setSaved(false); setRaw(event.target.value) }} spellCheck={false} />
          </label>
        ) : (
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
        )}
        {error && <p role="alert" className="text-sm text-danger">{error}</p>}
        {settings.restartRequired && <p role="status" className="text-sm text-warning">Saved. Start or restart the battlegroup to apply.</p>}
        {saved && !settings.restartRequired && <p role="status" className="text-sm text-success">Director settings saved.</p>}
        <div className="flex flex-wrap justify-end gap-2">
          <button type="button" className="btn-secondary" disabled={saving} onClick={() => dialog.current?.close()}>Close</button>
          {error && <button type="button" className="btn-secondary" disabled={saving} onClick={() => void reload()}>Reload settings</button>}
          <button type="submit" className="btn-primary" disabled={saving || !dirty}>{saving ? 'Working…' : 'Save settings'}</button>
        </div>
      </form>
    </dialog>
  )
}
