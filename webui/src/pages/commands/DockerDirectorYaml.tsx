import { useEffect, useRef, useState, type FormEvent } from 'react'
import { api } from '../../api/client'

export type DirectorYaml = { yaml: string; revision: string; restartRequired: boolean }

const endpoint = '/api/docker/director-yaml'

export function DockerDirectorYaml({ initial, onClose }: { initial: DirectorYaml; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const fileInput = useRef<HTMLInputElement>(null)
  const [snapshot, setSnapshot] = useState(initial)
  const [draft, setDraft] = useState(initial.yaml)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => { dialog.current?.showModal() }, [])

  function download() {
    const url = URL.createObjectURL(new Blob([draft], { type: 'application/yaml' }))
    const link = document.createElement('a')
    link.href = url
    link.download = 'director.yaml'
    link.click()
    window.setTimeout(() => URL.revokeObjectURL(url), 1000)
  }

  async function loadFile(file: File | undefined) {
    if (!file) return
    setError('')
    try {
      if (file.size > 512 * 1024) throw new Error('Choose a Director YAML file of up to 512 KiB.')
      const text = await file.text()
      if (text.split(/\r?\n/, 1)[0] !== snapshot.yaml.split('\n', 1)[0]) {
        throw new Error('Download the current Director YAML before editing it in vi.')
      }
      setDraft(text)
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause))
    }
  }

  async function update(save: boolean) {
    setError('')
    setBusy(true)
    try {
      const next = await api<DirectorYaml>(endpoint, save
        ? { method: 'PUT', body: JSON.stringify({ yaml: draft, revision: snapshot.revision }) }
        : undefined)
      setSnapshot(next)
      setDraft(next.yaml)
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause))
    } finally {
      setBusy(false)
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    void update(true)
  }

  return <dialog ref={dialog} aria-labelledby="director-yaml-title" onClose={onClose}
    className="m-auto max-h-[85dvh] w-[calc(100%-2rem)] max-w-3xl overflow-y-auto rounded-xl border border-border bg-surface p-5 text-text shadow-xl backdrop:bg-black/70">
    <form onSubmit={submit} className="space-y-4">
      <h2 id="director-yaml-title" className="text-lg font-semibold">Edit Director YAML</h2>
      <p className="text-sm text-text-muted">
        Review the BattleGroup configuration and edit the director.ini block. Use Settings → IP configurations to change the advertised address.
        Saved changes apply on the next battlegroup start.
      </p>
      <p className="overflow-x-auto rounded border border-border p-2 text-xs">
        <code>sudo sh ~/.local/share/dst-docker/current/bin/dst-docker edit-director</code>
      </p>
      <label className="block space-y-1 text-sm">
        <span>Director configuration</span>
        <textarea className="input w-full font-mono" rows={16} value={draft} disabled={busy}
          onChange={event => setDraft(event.target.value)} spellCheck={false} />
      </label>
      {error && <p role="alert" className="text-sm text-danger">{error}</p>}
      {snapshot.restartRequired && <p role="status" className="text-sm text-warning">Saved. Start or restart the battlegroup to apply.</p>}
      <input ref={fileInput} type="file" accept=".yaml,.yml" hidden onChange={event => {
        void loadFile(event.target.files?.[0])
        event.target.value = ''
      }} />
      <div className="flex flex-wrap justify-end gap-2">
        <button type="button" className="btn-secondary" disabled={busy} onClick={download}>Download YAML</button>
        <button type="button" className="btn-secondary" disabled={busy} onClick={() => fileInput.current?.click()}>Load YAML</button>
        {error && <button type="button" className="btn-secondary" disabled={busy} onClick={() => void update(false)}>Reload YAML</button>}
        <button type="button" className="btn-secondary" disabled={busy} onClick={() => dialog.current?.close()}>Close</button>
        <button type="submit" className="btn-primary" disabled={busy || draft === snapshot.yaml}>Save settings</button>
      </div>
    </form>
  </dialog>
}
