import { createPortal } from 'react-dom'
import { useEffect, useMemo, useRef, useState } from 'react'
import { api, withOnlinePlayerGuard } from '../../api/client'
import { NumericSettingControl, RETAIL_SETTING_GUIDANCE } from './OfficialRetailServerSettingsCard'
import { Link } from '../../router'
import { Icon } from '../../components/Icon'

type File = 'server' | 'game' | 'engine'
type Field = { globalValue?: string; mapOverride?: boolean; id: string; key: string; label: string; group: string; type: string; value: string; editable: boolean; inverted?: boolean; default?: string; help?: string; min?: number; max?: number; clientApply?: boolean; options?: (string | { value: string; label: string })[] }
type Target = { id: string; map: string; label: string }
type Snapshot = { targets: Target[]; target: string; file: File; revision: string; raw: string; overridden: boolean; pendingRestart: boolean; adapterReady: boolean; running?: boolean; fields: Field[] }
const fileNames: Record<File, string> = { server: 'Custom Server Settings', game: 'Game.ini', engine: 'Engine.ini' }
const globalTarget: Target = { id: 'global', map: 'global', label: 'Global' }
const draftKey = (target: string, file: File) => `dst.docker.map-draft.${target}.${file}`
function savedChoice(key: string) {
  try { return sessionStorage.getItem(`dst.docker.map-settings.${key}`) ?? '' } catch { return '' }
}
function readDraft(target: string, file: File): { snapshot: Snapshot; values: Record<string, string> } | null {
  try {
    const draft = JSON.parse(sessionStorage.getItem(draftKey(target, file)) ?? 'null')
    return draft?.snapshot?.target === target && draft.snapshot.file === file && draft.values && Array.isArray(draft.snapshot.fields) ? draft : null
  } catch { return null }
}
const valuesFrom = (snapshot: Snapshot) => Object.fromEntries(snapshot.fields.map(field => [field.id, field.value]))
const messageOf = (error: unknown) => error instanceof Error ? error.message : String(error)

function validation(field: Field, value: string) {
  if (!field.editable || value === '') return ''
  if (field.type === 'int' || field.type === 'float') {
    const number = Number(value)
    if (!Number.isFinite(number) || (field.type === 'int' && !/^-?\d+$/.test(value))) return 'Enter a valid ' + (field.type === 'int' ? 'whole number.' : 'number.')
    if (field.min !== undefined && number < field.min) return `Minimum: ${field.min}`
    if (field.max !== undefined && number > field.max) return `Maximum: ${field.max}`
  }
  return ''
}

export type RuleFilter = 'all' | 'edited' | 'different'
export type MapEditor = {
  ruleFilter?: RuleFilter
  setRuleFilter?: (filter: RuleFilter) => void
  label: string
  fields: Field[]
  values: Record<string, string>
  overridden: boolean
  busy: boolean
  change: (key: string, value: string) => void
}
export function PerMapSettings({ actions, children, onDirtyChange, onTargetChange, initialTarget = '', scopeLocked = false }: { actions?: HTMLElement | null; children?: (map?: MapEditor) => React.ReactNode; onDirtyChange?: (dirty: boolean) => void; onTargetChange?: (target: string) => void; initialTarget?: string; scopeLocked?: boolean }) {
  const [ruleFilter, setRuleFilter] = useState<RuleFilter>('all')
  const [targets, setTargets] = useState<Target[]>([globalTarget])
  const [target, setTarget] = useState(() => initialTarget || 'global')
  const [file, setFile] = useState<File>(() => { return 'server' })
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null)
  const [values, setValues] = useState<Record<string, string>>({})
  const [category, setCategory] = useState('')
  const [query, setQuery] = useState(() => savedChoice('query'))
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  useEffect(() => {
    if (!actions || !message) return
    const timer = window.setTimeout(() => setMessage(''), 5000)
    return () => window.clearTimeout(timer)
  }, [actions, message])
  const [restartTick, setRestartTick] = useState(0)
  const [restartInFlight, setRestartInFlight] = useState(false)
  const [mapProgress, setMapProgress] = useState<{ phase: string; detail: string } | null>(null)
  const editorState = useRef({ dirty: false, pending: false })
  const sequence = useRef(0)
  const drafts = useRef(new Map<string, { snapshot: Snapshot; values: Record<string, string> }>())
  const snapshotMatches = snapshot?.target === target && snapshot?.file === file
  const fields = snapshotMatches ? snapshot.fields : []
  const changes = useMemo(() => Object.fromEntries(fields.filter(field => field.editable && (values[field.id] ?? '') !== field.value).map(field => [field.id, values[field.id] ?? ''])), [fields, values])
  const dirty = Object.keys(changes).length > 0
  const invalid = fields.some(field => validation(field, values[field.id] ?? ''))
  const global = target === 'global'
  editorState.current = { dirty, pending: !!snapshot?.pendingRestart }
  const label = targets.find(item => item.id === target)?.label ?? 'selected map'
  useEffect(() => {
    try { for (const [key, value] of Object.entries({ target, file, query })) sessionStorage.setItem(`dst.docker.map-settings.${key}`, value) } catch { /* Storage may be disabled. */ }
  }, [target, file, query])

  useEffect(() => { onDirtyChange?.(dirty); return () => onDirtyChange?.(false) }, [dirty, onDirtyChange])


  const load = async (selected: string, kind: File) => {
    const request = ++sequence.current
    setBusy(true); setError(''); setSnapshot(null)
    try {
      const catalog = await api<{ targets: Target[] }>(`/api/docker/map-settings?file=${kind}`)
      if (request !== sequence.current) return
      const available = [globalTarget, ...catalog.targets.filter(item => item.id !== 'global' && /^(?:Survival|DeepDesert|PolarCap)_[1-9][0-9]*$/.test(item.map))]
      setTargets(available)
      if (!available.some(item => item.id === selected)) { setTarget('global'); onTargetChange?.('global'); return }
      if (children && selected === 'global') return
      const result = await api<Snapshot>(`/api/docker/map-settings?target=${encodeURIComponent(selected)}&file=${kind}`)
      if (request !== sequence.current) return
      if (selected) {
        const draft = drafts.current.get(draftKey(selected, kind)) ?? readDraft(selected, kind)
        setSnapshot(draft?.snapshot ?? result); setValues(draft?.values ?? valuesFrom(result))
        if (draft && draft.snapshot.revision !== result.revision) setError('The saved file changed while you were away. Your draft is preserved; discard it and Refresh to load the current file.')
      }
      else if (result.targets.length) setTarget(result.targets[0].id)
    } catch (e) { if (request === sequence.current) setError(messageOf(e)) }
    finally { if (request === sequence.current) setBusy(false) }
  }
  useEffect(() => { void load(target, file); return () => { sequence.current++ } }, [target, file])
  useEffect(() => {
    if (!snapshotMatches) return
    if (dirty && snapshot) drafts.current.set(draftKey(target, file), { snapshot, values })
    else drafts.current.delete(draftKey(target, file))
    try {
      if (dirty) sessionStorage.setItem(draftKey(target, file), JSON.stringify({ snapshot, values }))
      else sessionStorage.removeItem(draftKey(target, file))
    } catch { /* Editing remains available when browser storage is disabled. */ }
  }, [target, file, snapshot, snapshotMatches, values, dirty])
  const select = (nextTarget: string, nextFile: File) => {
    if (scopeLocked && (!children || global) && nextTarget !== target) return
    if (nextTarget === target && nextFile === file) return
    if (dirty && snapshotMatches && snapshot) {
      drafts.current.set(draftKey(target, file), { snapshot, values })
      try { sessionStorage.setItem(draftKey(target, file), JSON.stringify({ snapshot, values })) } catch { /* The in-memory draft remains available. */ }
    }
    if (nextTarget !== 'global' && nextFile === 'engine') nextFile = 'server'
    if (nextTarget === 'global') setRuleFilter('all')
    setTarget(nextTarget); setFile(nextFile); setCategory(''); setMessage('')
    if (nextTarget !== target) onTargetChange?.(nextTarget)
  }
  const save = async (inherit: boolean) => {
    if (!snapshotMatches || busy) return
    setBusy(true); setError(''); setMessage('')
    try {
      const result = await api<Snapshot>('/api/docker/map-settings', { method: 'PUT', body: JSON.stringify({ target, file, revision: snapshot.revision, updates: changes, inherit }) })
      setSnapshot(result); setValues(valuesFrom(result))
      if (global && file === 'game') window.dispatchEvent(new Event('dst:server-settings-saved'))
      drafts.current.delete(draftKey(target, file))
      setMessage(global ? `${fileNames[file]} saved as Global defaults. Each map inherits rules it has not overridden at its next start.` : `${fileNames[file]} saved for ${label}. ${result.pendingRestart ? 'Pending restart: this map will read the saved file at its next start.' : 'No restart is pending.'}`)
      try { sessionStorage.removeItem(draftKey(target, file)) } catch { /* Storage may be disabled. */ }
    } catch (e) { setError(messageOf(e)) }
    finally { setBusy(false) }
  }
  const restart = async () => {
    setBusy(true); setError('')
    setRestartInFlight(true); setMapProgress({ phase: 'Restarting', detail: `Requesting a restart of ${label}…` })
    try {
      await withOnlinePlayerGuard(force => api(`/api/docker/map-settings/restart${force ? '?force=true' : ''}`, { method: 'POST', body: JSON.stringify({ target }) }))
      setMessage(''); setRestartTick(value => value + 1)
    } catch (e) { setError(messageOf(e)); setRestartInFlight(false); setMapProgress({ phase: 'Restart failed', detail: messageOf(e) }) }
    finally { setBusy(false) }
  }
  useEffect(() => { setMapProgress(null); setRestartInFlight(false) }, [target, file])
  useEffect(() => {
    if (!target || target === 'global') return
    let stopped = false, checking = false, refreshed = false
    const check = async () => {
      if (checking) return
      checking = true
      try {
        const status = await api<{ metadata?: { operation?: { action: string; phase: string; partition?: number; error?: string }; services: { component: string; state: string; gameReady?: boolean }[] } }>('/api/docker/maps')
        if (stopped || !status.metadata) return
        const service = status.metadata.services.find(row => row.component === `game-${target}`)
        const operation = status.metadata.operation
        const ownRestart = operation?.action === 'maps.restart' && String(operation.partition) === target
        const failed = ownRestart && ['failed', 'interrupted'].includes(operation.phase)
        const restarting = ownRestart && operation.phase === 'running'
        const loading = !failed && !restarting && service?.state === 'running' && service.gameReady !== true
        setRestartInFlight(!!restarting || loading)
        setMapProgress(failed ? { phase: 'Restart failed', detail: operation.error || 'The restart did not finish. Review the error before retrying.' }
          : restarting ? { phase: 'Restarting', detail: `${label} is stopping and starting. Please wait.` }
          : loading ? { phase: 'Loading', detail: `${label} is running and waiting for its game-ready heartbeat.` }
          : service?.gameReady ? { phase: 'Ready', detail: `${label} has reported ready.` }
          : { phase: 'Stopped', detail: `${label} is not running.` })
        if (ownRestart && operation.phase === 'completed' && service?.gameReady && editorState.current.pending && !editorState.current.dirty && !refreshed) {
          refreshed = true; void load(target, file)
        }
      } catch (e) {
        if (!stopped) setMapProgress({ phase: 'Status unavailable', detail: `The restart status could not be checked: ${messageOf(e)}. Checking again automatically.` })
      } finally { checking = false }
    }
    void check()
    const timer = window.setInterval(() => { void check() }, 4_000)
    return () => { stopped = true; window.clearInterval(timer) }
  }, [target, file, restartTick])
  const categories = [...new Set(fields.map(field => field.group))]
  const visible = fields.filter(field => (!category || field.group === category) && `${field.label} ${field.key} ${field.help ?? ''}`.toLowerCase().includes(query.toLowerCase()))
  const saveButton = <button type="button" className="btn-primary" disabled={!dirty || !!invalid || busy || !snapshot?.adapterReady} onClick={() => void save(false)}>{global ? 'Save global defaults' : 'Save map settings'}{dirty ? ` (${Object.keys(changes).length})` : ''}</button>
  return <section className={children ? 'wr-shell' : 'card space-y-4 p-4 sm:p-5'} aria-label="Per-map settings">
    {children ? <div className="wr-scope">
      <label className="flex items-center gap-3 text-sm font-semibold">Editing
        <select className="map-management-input" value={target} disabled={busy || dirty || (global && scopeLocked)} onChange={e => select(e.target.value, 'server')}>
          {targets.map(t => <option key={t.id} value={t.id}>{t.id === 'global' ? 'Global settings' : t.label}</option>)}
        </select>
      </label>
      {!global && <label className="flex items-center gap-3 text-sm font-semibold">Settings group
        <select className="map-management-input" value={file} disabled={busy || dirty} onChange={e => select(target, e.target.value as File)}>
          <option value="server">World Rules</option>
          <option value="game">Security Zones</option>
        </select>
      </label>}
      <span className="text-sm text-text-muted">{global ? 'Applies unless overridden on a map' :
        snapshotMatches ? snapshot.overridden ? 'Map overrides · Other rules follow Global' : 'Using Global' : ''}</span>
    </div> : <>
    <div className="flex flex-wrap items-start justify-between gap-2"><div><h2 className="text-lg font-semibold">Map settings</h2><p className="mt-1 text-sm text-text-muted">{label} · {fileNames[file]}</p></div><span className="rounded border border-border px-3 py-1 text-sm">{dirty ? 'Unsaved changes' : snapshot?.pendingRestart ? snapshot.running === false ? 'Saved · next start' : 'Saved · pending restart' : global ? 'Global defaults' : 'Saved settings'}</span></div>
    <div className="grid gap-4 lg:grid-cols-[2fr_1fr]">
      <label className="space-y-1 text-sm">Map<select aria-label="Map" className="map-management-input w-full" value={target} disabled={busy || scopeLocked} onChange={event => select(event.target.value, file)}>{!targets.length && <option value="">Select a map</option>}{targets.map(item => <option key={item.id} value={item.id}>{item.label}</option>)}</select></label>
      <label className="space-y-1 text-sm">Settings file<select aria-label="Settings file" className="map-management-input w-full" value={file} disabled={busy} onChange={event => select(target, event.target.value as File)}>{(global ? Object.keys(fileNames) as File[] : ['server', 'game'] as File[]).map(kind => <option key={kind} value={kind}>{!global && kind === 'game' ? 'Security Zones' : fileNames[kind]}</option>)}</select></label>
    </div>
    <div className="grid gap-3 sm:grid-cols-2">
      <label className="space-y-1 text-sm">Setting category<select aria-label="Setting category" className="map-management-input w-full" value={category} onChange={event => setCategory(event.target.value)}><option value="">All ({fields.length})</option>{categories.map(group => <option key={group}>{group}</option>)}</select></label>
      <label className="space-y-1 text-sm">Find a setting<input className="map-management-input w-full" type="search" value={query} onChange={event => setQuery(event.target.value)} placeholder="Name, key or description" /></label>
    </div>
    </>}
    {children && global && children()}
    {busy && !snapshotMatches && <p role="status">Loading map settings…</p>}
    {!snapshotMatches && error && <p role="alert" className="text-danger">{error}</p>}
    {!global && mapProgress && (!children || restartInFlight || mapProgress.phase === 'Restart failed') && <div role="status" aria-live="polite" className="flex items-center gap-3 rounded-lg border border-border p-3 text-sm">
      {restartInFlight && <Icon name="Loader2" size={18} className="animate-spin shrink-0" />}
      <p><strong>{mapProgress.phase}</strong> · {mapProgress.detail}</p>
    </div>}
    {snapshotMatches && <>
      {!children && <details className="rounded-lg border border-border p-3 text-sm"><summary className="cursor-pointer">How these settings apply</summary><p className="mt-1 text-text-muted">Each map inherits Global World Rules except the rules you override on that map. Changes apply at the next map start.</p></details>}
      {!snapshot.adapterReady && <p className="text-warning">This map needs the updated DST adapter before per-map saves are available. Existing settings are preserved.</p>}
      {children && file === 'server' ? children({ ruleFilter, setRuleFilter, label, fields, values, overridden: snapshot.overridden, busy: busy || !snapshot.adapterReady,
        change: (key, value) => setValues(previous => ({ ...previous, [key]: value })) }) : <>
      {file === 'server' && <p className="text-sm text-text-muted">Custom Settings and UserGame PvP controls can overlap. Review both files when changing PvP.</p>}
      {file !== 'server' && <p className="text-sm text-text-muted">Structured settings are shown here. Complex arrays and startup console variables remain in the specialized global controls. Settings marked “Player files too” also require matching client configuration.</p>}
      <div aria-label="Map settings rows">{visible.map((field, index) => {
        const guidance = file === 'server' ? RETAIL_SETTING_GUIDANCE[field.key] : undefined
        const defaultValue = field.default ?? guidance?.defaultValue
        const value = values[field.id] ?? ''
        const problem = validation(field, value)
        const options = field.type === 'bool' ? [{ value: 'True', label: field.inverted ? 'Disabled' : 'Enabled' }, { value: 'False', label: field.inverted ? 'Enabled' : 'Disabled' }] : field.options ?? []
        const defaultOption = options.find(option => {
          const optionValue = typeof option === 'string' ? option : option.value
          return optionValue.toLowerCase() === defaultValue?.toLowerCase()
        })
        const defaultLabel = typeof defaultOption === 'string' ? defaultOption : defaultOption?.label
        return <div key={field.id} className="grid min-w-0 gap-3 border-b border-border/70 py-4 last:border-b-0 lg:grid-cols-[minmax(0,1fr)_minmax(16rem,24rem)] lg:items-center">
          {(index === 0 || visible[index - 1].group !== field.group) && <h3 className="text-sm font-semibold uppercase text-text-muted lg:col-span-2">{field.group}</h3>}
          <div className="min-w-0 space-y-2">
          <label htmlFor={`map-setting-${field.id}`} className="block font-semibold">{field.label}</label><p className="break-all font-mono text-xs text-text-muted">{field.key}</p>
          {(field.help || guidance?.effect) && <p className="text-sm text-text-muted">{field.help ?? guidance?.effect}</p>}
          </div><div className="min-w-0 space-y-2">
          <div>{options.length ? <select id={`map-setting-${field.id}`} className="map-management-input w-full" disabled={busy || !field.editable} value={value} onChange={event => setValues(previous => ({ ...previous, [field.id]: event.target.value }))}><option value="">{!global && file === 'game' ? 'Inherit Global' : defaultLabel ? `Game default (${defaultLabel})` : 'Game default (unset)'}</option>{options.map(option => { const item = typeof option === 'string' ? { value: option, label: option } : option; return <option key={item.value} value={item.value}>{item.label}</option> })}</select> : ['int', 'float'].includes(field.type) && file === 'server' ? <NumericSettingControl inputId={`map-setting-${field.id}`} setting={{ key: field.key, label: field.label, type: field.type as 'int' | 'float', value: defaultValue ?? '', valid: true, min: field.min, max: field.max }} disabled={busy || !field.editable} value={value} wheelOnHover showUnsetSlider={defaultValue !== undefined} unsetPlaceholder={defaultValue} onChange={next => setValues(previous => ({ ...previous, [field.id]: next }))} onCommit={() => {}} /> : <input id={`map-setting-${field.id}`} className="map-management-input w-full" disabled={busy || !field.editable} value={value} placeholder={defaultValue ? `Game default: ${defaultValue}` : 'Not configured'} onChange={event => setValues(previous => ({ ...previous, [field.id]: event.target.value }))} />}</div>
          {(field.min !== undefined || field.max !== undefined) && <p className="text-xs text-text-muted">Allowed: {field.min ?? 'no minimum'}–{field.max ?? 'no maximum'}</p>}
          {!global && (field.mapOverride ? <button type="button" className="text-xs text-accent" disabled={busy || !field.editable || !value} onClick={() => setValues(previous => ({ ...previous, [field.id]: '' }))}>{value ? 'Map override · Use Global' : 'From Global after save'}</button> : <span>{value !== field.value ? 'Map override after save' : 'From Global'}</span>)}
          {field.clientApply && <p className="text-xs text-warning">Player files too</p>}
          {problem && <p role="alert" className="text-sm text-danger">{problem}</p>}
          {defaultValue !== undefined && field.editable && <button type="button" className="text-xs text-accent" disabled={busy} onClick={() => setValues(previous => ({ ...previous, [field.id]: defaultValue }))}>Use default ({defaultValue})</button>}
          </div>
        </div>
      })}</div>
      {!visible.length && <p>No settings match this filter.</p>}
      </>}

      {!global && snapshot.pendingRestart && <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-warning/40 p-3"><p><strong>{snapshot.running === false ? 'Saved for next start' : 'Pending restart'}</strong> · {snapshot.running === false ? `${label} is stopped. Its saved settings will load when it next starts.` : `Saved settings for ${label} have not been loaded by a new map process.`}</p>{snapshot.running !== false && <button type="button" className="btn-secondary" disabled={busy || dirty || restartInFlight} onClick={() => void restart()}>{restartInFlight ? 'Restart in progress…' : 'Restart this map'}</button>}<button type="button" className="btn-secondary" disabled={busy || dirty} onClick={() => void load(target, file)}>Check applied status</button></div>}
      {children && invalid && <p role="alert" className="text-danger">Review the highlighted values before saving.</p>}
      <div className="sticky bottom-2 z-10 flex flex-wrap items-center gap-2 rounded-lg border border-border bg-base p-3 shadow-lg" aria-label="Save map settings controls">
        {error && <p role="alert" className="w-full text-sm text-danger">Settings not saved. {error}</p>}
        {message && (actions ? createPortal(
          <div role="status" className="fixed bottom-4 right-4 z-40 max-w-[min(28rem,92vw)] rounded-lg border border-border-bright bg-surface px-4 py-3 text-sm text-text shadow-xl">
            {message} <button type="button" className="text-accent-bright underline" onClick={() => setMessage('')}>Dismiss</button>
          </div>, document.body) : <p role="status" className="w-full text-sm text-success">{message}</p>)}
        {busy && <p role="status" className="w-full text-sm text-text-muted">Applying…</p>}
        {actions ? createPortal(saveButton, actions) : saveButton}
        <button type="button" className="btn-secondary" disabled={!dirty || busy} onClick={() => { setValues(valuesFrom(snapshot)); setError('') }}>Discard changes</button>
        <details className="relative"><summary className="btn-secondary cursor-pointer list-none">{children ? 'Map options' : 'More'}</summary><div className="absolute bottom-full right-0 mb-2 flex w-52 flex-col gap-2 rounded-lg border border-border bg-base p-2 shadow-lg">
        <button type="button" className="btn-secondary" disabled={busy} onClick={() => setValues(previous => {
          const next = { ...previous }
          for (const field of fields) {
            const value = field.default ?? (file === 'server' ? RETAIL_SETTING_GUIDANCE[field.key]?.defaultValue : undefined)
            if (field.editable && value !== undefined) next[field.id] = value
          }
          return next
        })}>Restore defaults</button>
        <button type="button" className="btn-secondary" disabled={busy || dirty} onClick={() => void load(target, file)}>Refresh</button>
        {!global && <button type="button" className="btn-secondary" disabled={!snapshot.overridden || dirty || busy || !snapshot.adapterReady} onClick={() => void save(true)}>{children ? 'Reset all map overrides' : 'Use global settings'}</button>}
        </div></details>
        <span className="text-xs text-text-muted">Changes apply at the next map start.</span>
      </div>
      <details className="rounded-lg border border-border p-3"><summary className="cursor-pointer text-sm">View saved INI for {label}</summary><p className="my-2 text-xs text-text-muted">This view includes inherited rules and saved overrides. Unsaved changes above are not included.</p><textarea className="map-management-input h-56 w-full font-mono text-xs" aria-label="Saved map INI" readOnly value={snapshot.raw} /></details>
    </>}
    {!children && <div className="flex flex-wrap gap-3 text-sm"><button type="button" className="text-accent" disabled={busy || scopeLocked} onClick={() => select('global', file)}>Global defaults</button><Link to="/server-settings?section=tools" className="text-accent">Specialized editors</Link><Link to="/map?view=lifecycle" className="text-accent">Back to Maps &amp; memory</Link></div>}
  </section>
}
