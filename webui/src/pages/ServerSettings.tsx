import { SettingsTools } from './gameconfig/SettingsTools'
import { useCallback, useEffect, useRef, useState } from 'react'
import { api, PlayerGuardCancelledError, withOnlinePlayerGuard } from '../api/client'
import { Icon } from '../components/Icon'
import { PageHeader } from '../components/PageHeader'
import { useStatus } from '../hooks/useStatus'
import { OfficialRetailServerSettingsCard } from './gameconfig/OfficialRetailServerSettingsCard'
import { GameplaySettings, type RuleView } from './gameconfig/GameplaySettings'
import { PerMapSettings } from './gameconfig/PerMapSettings'
import { ServerIniBackups } from './gameconfig/ServerIniBackups'
import { RegisTankSetup } from './gameconfig/RegisTankSetup'
import { GameConfig } from './GameConfig'
import { StartupSettingsSync } from './gameconfig/StartupSettingsSync'
import { ConfirmationModal } from '../components/ConfirmationModal'
import { SettingsApplyContext, type SettingsDraft } from './gameconfig/settingsApplyContext'
import type { StatusSnapshot } from '../api/types'
import { clearSettingsApplyResult, runSettingsApply, useSettingsApplyOperation } from '../hooks/useSettingsApplyOperation'
import { withManagedHost } from '../util/managedHostStatus'
import { useNavigate, useSearch } from '../router'

type LaunchResult = {
  ok: boolean
  name: string
  mode: string
  pid: number | null
  started: string
}
type ServerSettingsSection = 'additional' | 'maps' | 'official' | 'advanced' | 'client' | 'tools' | 'maintenance'

const readApplyStatus = async () => withManagedHost(await api<StatusSnapshot>('/api/status/refresh', {
  method: 'POST', body: JSON.stringify({ lifecycleOnly: true }),
}))

export function AdvancedServerSettings() { return <ServerSettings initialSection="advanced" /> }

export function ServerSettings({ initialSection = 'official' }: { initialSection?: 'official' | 'advanced' } = {}) {
  const docker = import.meta.env.VITE_DST_EDITION === 'docker'
  const requestedSection = new URLSearchParams(useSearch()).get('section')
  const navigate = useNavigate()
  const appliedSectionRequest = useRef<string | null>(null)
  const { status, forceRefresh } = useStatus()
  const [launchingStop, setLaunchingStop] = useState(false)
  const [launchingStart, setLaunchingStart] = useState(false)
  const [startRequested, setStartRequested] = useState(false)
  const [settingsBusy, setSettingsBusy] = useState(true)
  const [tankSetupBusy, setTankSetupBusy] = useState(false)
  const [stopRequested, setStopRequested] = useState(false)
  const [localStopError, setStopError] = useState<string | null>(null)
  const [localStopMessage, setStopMessage] = useState<string | null>(null)
  const [playerFile, setPlayerFile] = useState<'Game.ini' | 'Engine.ini'>()
  const [section, setSection] = useState<ServerSettingsSection>(() => requestedSection && ['official', 'advanced', 'client', 'tools', 'maintenance', ...(docker ? ['maps', 'additional'] : [])].includes(requestedSection) ? requestedSection as ServerSettingsSection : docker && initialSection === 'official' ? 'maps' : initialSection)
  const rules = section === 'maps' || section === 'additional'
  const ruleView = useRef<RuleView | null>(null)
  const [mapTarget, setMapTarget] = useState('global')
  const [mapActions, setMapActions] = useState<HTMLDivElement | null>(null)
  const [mapDraftDirty, setMapDraftDirty] = useState(false)
  useEffect(() => {
    if (!docker) return
    const show = () => { if (!mapDraftDirty) setSection('client') }
    window.addEventListener('dst:player-instructions', show)
    return () => window.removeEventListener('dst:player-instructions', show)
  }, [docker, mapDraftDirty])
  const drafts = useRef(new Map<string, SettingsDraft>())
  const [summary, setSummary] = useState<{ changes: SettingsDraft['changes']; ready: boolean }>({ changes: [], ready: false })
  const [reviewOpen, setReviewOpen] = useState(false)
  const applyOperation = useSettingsApplyOperation()
  const applying = applyOperation.running
  useEffect(() => {
    if (!requestedSection) appliedSectionRequest.current = null
    if (!applying && !reviewOpen && !mapDraftDirty && requestedSection && requestedSection !== appliedSectionRequest.current && ['official', 'advanced', 'client', 'tools', 'maintenance', ...(docker ? ['maps', 'additional'] : [])].includes(requestedSection)) {
      appliedSectionRequest.current = requestedSection
      setSection(requestedSection as typeof section)
    }
  }, [requestedSection, docker, applying, reviewOpen, mapDraftDirty])
  const chooseSection = (next: typeof section) => {
    setPlayerFile(undefined)
    if (next !== 'maps' && next !== 'additional' && !mapDraftDirty) setMapTarget('global')
    setSection(next)
    const location = new URL(window.location.href)
    location.searchParams.set('section', next)
    navigate(location.pathname + location.search + location.hash)
  }
  const mapOnly = rules && mapTarget !== 'global'
  const stopError = docker ? localStopError : applyOperation.error ?? localStopError
  const stopMessage = docker ? localStopMessage : applyOperation.message ?? localStopMessage
  const reviewingRef = useRef(false)
  const [managed, setManaged] = useState<boolean | null>(null)
  const [startAfterApply, setStartAfterApply] = useState(false)
  const register = useCallback((id: string, draft: SettingsDraft | null) => {
    if (draft) drafts.current.set(id, draft)
    else drafts.current.delete(id)
    const entries = [...drafts.current.values()]
    const changed = entries.filter(entry => entry.changes.length > 0)
    const next = { changes: entries.flatMap(entry => entry.changes), ready: entries.length === (drafts.current.has('time of day') ? 3 : 2) && (changed.length ? changed : entries).every(entry => entry.ready) }
    setSummary(previous => JSON.stringify(previous) === JSON.stringify(next) ? previous : next)
  }, [])

  const saveDockerSettings = async () => {
    if (applying || !summary.ready || !summary.changes.length) return
    setStopMessage(null); setStopError(null)
    const selected = [...drafts.current.entries()].filter(([,draft]) => draft.changes.length > 0).map(([id,draft]) => [id,draft.snapshot?.() ?? draft] as const)
    // Time settings merge into the latest UserGame.ini after ordinary field edits.
    selected.sort(([a], [b]) => Number(a === 'time of day') - Number(b === 'time of day'))
    await runSettingsApply(async update => {
      const saved: string[] = []
      const notices: string[] = []
      let needsPlayerIni = false
      try {
        for (const [,draft] of selected) await draft.validate?.()
        for (const [id,draft] of selected) {
          update({stage:'saving',message:`Saving ${id} settings…`})
          const result = await draft.apply()
          if (result?.notice) notices.push(result.notice)
          if (result?.needsPlayerIni) needsPlayerIni = true
          saved.push(id)
        }
        window.dispatchEvent(new Event('dst:server-settings-saved'))
        const guidance = needsPlayerIni ? ' Share the matching INI instructions from Player Compatibility.' : ''
        update({message:['Settings saved. Startup rules load at the next map start.' + guidance, ...notices].join(' ')})
        try { await forceRefresh() } catch { /* Saved files are already verified. */ }
      } catch (error) {
        update({message:null,error:`${error instanceof Error ? error.message : String(error)}${saved.length ? ` Already saved: ${saved.join(', ')}.` : ''}`})
      }
    })
  }
  const review = async () => {
    if (docker) { await saveDockerSettings(); return }
    if (applying || reviewingRef.current) return
    reviewingRef.current = true
    clearSettingsApplyResult()
    setStopError(null)
    try {
      const preference = await api<{ enabled: boolean }>('/api/gameconfig/retail-startup-sync')
      if (typeof preference.enabled !== 'boolean') throw new Error('Configuration management status is unavailable. Try again before applying.')
      setManaged(preference.enabled)
      setStartAfterApply(preference.enabled)
      setReviewOpen(true)
    } catch (e) { setStopError(e instanceof Error ? e.message : String(e)) }
    finally { reviewingRef.current = false }
  }

  const applyReviewed = async () => {
    if (applying || !summary.ready || managed === null) return
    setReviewOpen(false); setStopError(null); setStopMessage(null)
    const selected = [...drafts.current.entries()]
      .filter(([, draft]) => draft.changes.length > 0)
      .map(([id, draft]) => [id, draft.snapshot?.() ?? draft] as const)
    await runSettingsApply(async update => {
      const saved: string[] = []
      let stoppedForApply = false
      let writesAttempted = false
      try {
        const preference = await api<{ enabled: boolean }>('/api/gameconfig/retail-startup-sync')
        if (preference.enabled !== managed) throw new Error('Configuration management changed. Review the apply plan again.')
        for (const [, draft] of selected) await draft.validate?.()
        update({ message: 'Checking the server before applying settings…' })
        let current = await readApplyStatus()
        if (!current.vm?.running || !['running', 'stopped'].includes(current.bg?.state ?? '')) throw new Error('Wait until the battlegroup is running or fully stopped, then review again.')
        if (current.bg?.state !== 'stopped' || current.bg.gameServers?.length !== 0) {
          update({ stage: 'stopping', message: 'Requesting battlegroup shutdown…' })
          await withOnlinePlayerGuard(force => api(`/api/commands/run/stop${force ? '?force=true' : ''}`, { method: 'POST' }))
          stoppedForApply = true
          update({ stage: 'stopping', message: 'Confirming battlegroup shutdown with the server…' })
          const deadline = Date.now() + 180_000
          while (current.bg?.state !== 'stopped' || current.bg.gameServers?.length !== 0) {
            if (Date.now() > deadline) throw new Error('Timed out waiting for every server pod to stop. No settings were saved. Check Server Overview before retrying.')
            await new Promise<void>(resolve => window.setTimeout(resolve, 1000))
            current = await readApplyStatus()
            if (!current.vm?.running) throw new Error('The server became unavailable. No further settings were saved.')
          }
        }
        update({ stage: 'checking', message: 'Battlegroup stopped. Checking the reviewed settings before saving…' })
        // Recheck the files after stopping, before the first write. Never replace a
        // manual edit with an older form snapshot.
        for (const [, draft] of selected) await draft.validate?.()
        for (const [id, draft] of selected) {
          update({ stage: 'saving', message: `Battlegroup stopped. Saving reviewed ${id} settings…` })
          writesAttempted = true
          await draft.apply(); saved.push(id)
          if (docker) setSection('client')
        }
        if (docker && saved.length) window.dispatchEvent(new Event('dst:server-settings-saved'))
        if (managed && startAfterApply) {
          update({ stage: 'starting', message: 'Settings saved. Applying configuration and starting the battlegroup…' })
          const result = await withOnlinePlayerGuard(force => api<{ message: string }>(`/api/gameconfig/reload-pods${force ? '?force=true' : ''}`, {
            method: 'POST', body: JSON.stringify({ startStopped: true }),
          }))
        update({ message: `${saved.length ? 'Reviewed settings saved. ' : ''}${result.message} Check Server Overview for readiness.` })
      } else {
        update({ message: managed
          ? 'Reviewed settings saved. The battlegroup remains stopped; use Review & Apply with Start afterward when ready.'
          : 'Settings saved to files only. DST management is off; deployment remains under your manual control. The battlegroup remains stopped.' })
      }
      try { await forceRefresh() } catch { update({ error: 'The apply sequence finished, but status refresh failed. Check Server Overview for readiness.' }) }
    } catch (e) {
      if (e instanceof PlayerGuardCancelledError) update({ message: saved.length ? 'Reviewed changes saved; server start was cancelled. The battlegroup remains stopped.' : 'Apply cancelled. No settings were saved.' })
      else { update({ message: null, error: `${e instanceof Error ? e.message : String(e)}${saved.length ? ` Already saved: ${saved.join(', ')}.` : ''}${writesAttempted ? ' Some file writes may have completed. The battlegroup was not started. Refresh affected files and review the remaining changes before retrying.' : stoppedForApply ? ' The stop command was sent; no settings were saved. Check Server Overview.' : ''}` }) }
    }
    })
  }
  const stopRefreshInFlight = useRef(false)
  const vmRunning = status?.vm?.running === true
  const bgState = status?.bg?.state ?? 'unknown'
  const serverPodCount = status?.bg?.gameServers?.length ?? null
  const fullyStopped = bgState === 'stopped' && serverPodCount === 0
  const canStop = !applying && !launchingStop && !launchingStart && !stopRequested && !startRequested
  const settingsRefreshKey = `${bgState}:${serverPodCount ?? 'unknown'}`
  const canStart = !applying
    && !settingsBusy
    && !tankSetupBusy
    && !launchingStop
    && !launchingStart
    && !startRequested
  const handleSettingsActionStateChange = useCallback((busy: boolean) => {
    setSettingsBusy(busy)
  }, [])

  useEffect(() => {
    if (fullyStopped && stopRequested) {
      setStopRequested(false)
      setStopError(null)
      setStopMessage('Battlegroup stopped. Reviewed server settings can now be saved.')
    }
  }, [fullyStopped, stopRequested])

  useEffect(() => {
    if (!stopRequested || fullyStopped) return
    if (!vmRunning || !['running', 'stopping', 'stopped'].includes(bgState)) {
      setStopRequested(false)
      setStopError(`Stop launched, but status polling ended because the battlegroup is ${vmRunning ? bgState : 'unavailable'}. Check the console for authoritative progress.`)
      return
    }
    let cancelled = false
    let timer: number
    const refreshUntilFullyStopped = async () => {
      if (stopRefreshInFlight.current) {
        if (!cancelled) timer = window.setTimeout(() => void refreshUntilFullyStopped(), 1000)
        return
      }
      stopRefreshInFlight.current = true
      try {
        await forceRefresh()
      } catch (e) {
        setStopError(`Stop launched, but status refresh failed: ${e instanceof Error ? e.message : String(e)}`)
      } finally {
        stopRefreshInFlight.current = false
        if (!cancelled) timer = window.setTimeout(() => void refreshUntilFullyStopped(), 1000)
      }
    }
    timer = window.setTimeout(() => void refreshUntilFullyStopped(), 1000)
    return () => {
      cancelled = true
      window.clearTimeout(timer)
    }
  }, [bgState, forceRefresh, fullyStopped, stopRequested, vmRunning])

  useEffect(() => {
    if (bgState === 'running' && startRequested) {
      setStartRequested(false)
      setStopMessage('Battlegroup reports running. Check Server Overview for map readiness.')
    }
  }, [bgState, startRequested])

  useEffect(() => {
    if (!startRequested || bgState === 'running') return
    let cancelled = false
    let timer: number
    const refreshUntilRunning = async () => {
      try {
        await forceRefresh()
      } catch (e) {
        setStopError(`Start launched, but status refresh failed: ${e instanceof Error ? e.message : String(e)}`)
      } finally {
        if (!cancelled) timer = window.setTimeout(() => void refreshUntilRunning(), 1000)
      }
    }
    timer = window.setTimeout(() => void refreshUntilRunning(), 1000)
    return () => {
      cancelled = true
      window.clearTimeout(timer)
    }
  }, [bgState, forceRefresh, startRequested])

  const stopBattlegroup = async () => {
    if (!canStop) return
    clearSettingsApplyResult()
    setLaunchingStop(true)
    setStopError(null)
    setStopMessage(null)
    try {
      await withOnlinePlayerGuard(force =>
        api<LaunchResult>(`/api/commands/run/stop${force ? '?force=true' : ''}`, { method: 'POST' }),
      )
      setStopRequested(true)
      setStopMessage(docker ? 'Stop launched.' : 'Stop launched. Settings can be saved after the battlegroup is fully stopped and all server pods exit.')
      stopRefreshInFlight.current = true
      try {
        await forceRefresh()
      } catch (e) {
        setStopError(`Stop launched, but status refresh failed: ${e instanceof Error ? e.message : String(e)}`)
      } finally {
        stopRefreshInFlight.current = false
      }
    } catch (e) {
      if (e instanceof PlayerGuardCancelledError) return
      setStopError(`Stop failed: ${e instanceof Error ? e.message : String(e)}`)
    } finally {
      setLaunchingStop(false)
    }
  }

  const startBattlegroup = async () => {
    if (!canStart) return
    clearSettingsApplyResult()
    setLaunchingStart(true)
    setStopError(null)
    setStopMessage(null)
    try {
      await api<LaunchResult>('/api/commands/run/start', { method: 'POST' })
      setStartRequested(true)
      setStopMessage('Start launched. Waiting for the battlegroup to report running.')
      try {
        await forceRefresh()
      } catch (e) {
        setStopError(`Start launched, but status refresh failed: ${e instanceof Error ? e.message : String(e)}`)
      }
    } catch (e) {
      setStopError(`Start failed: ${e instanceof Error ? e.message : String(e)}`)
    } finally {
      setLaunchingStart(false)
    }
  }

  const stopLabel = launchingStop
    ? 'Launching stop…'
    : stopRequested || bgState === 'stopping'
      ? 'Stopping battlegroup…'
      : bgState === 'starting'
        ? 'Battlegroup starting…'
        : bgState === 'updating'
          ? 'Battlegroup updating…'
          : 'Stop Battlegroup'

  const saveButton = <button className="btn-primary" type="button" disabled={!vmRunning || !summary.ready || (docker && !summary.changes.length) || applying || reviewOpen || launchingStart || launchingStop || stopRequested || startRequested || tankSetupBusy} onClick={() => void review()}>{applying ? 'Applying settings…' : docker ? 'Save settings' : 'Review & Apply'}{summary.changes.length > 0 ? ` (${summary.changes.length})` : ''}</button>
  const lifecycle = <>
      <div className="card mb-4 flex flex-wrap items-center justify-between gap-3 border-warning/30 p-4">
        <div className="min-w-0">
          <div className="text-sm font-semibold text-text">Manual battlegroup stop</div>
          <div className="mt-1 text-xs text-text-muted">
            Current state: <span className="font-mono">{bgState}</span>
            {serverPodCount !== null ? ` · ${serverPodCount} server pod${serverPodCount === 1 ? '' : 's'}` : ''}
          </div>
        </div>
        <div className="flex items-center gap-2">
          <span className="pill-info"><Icon name="SquareTerminal" size={10} /> Console</span>
          <button
            type="button"
            className="btn-danger"
            disabled={!canStop}
            onClick={() => void stopBattlegroup()}
            title={canStop
              ? 'Stop the battlegroup using DST’s guarded stop command'
              : `Stop is unavailable while the battlegroup is ${bgState}`}
          >
            <Icon
              name={launchingStop || stopRequested || bgState === 'stopping' ? 'Loader2' : 'Square'}
              size={14}
              className={launchingStop || stopRequested || bgState === 'stopping' ? 'animate-spin' : ''}
            />
            {stopLabel}
          </button>
        </div>
      </div>
      <div className="card mb-4 flex flex-wrap items-center justify-between gap-3 border-success/30 p-4">
        <div className="min-w-0">
          <div className="text-sm font-semibold text-text">Start battlegroup</div>
          <div className="mt-1 text-xs text-text-muted">
            Start uses DST’s existing command and reports its authoritative availability response.
          </div>
        </div>
        <div className="flex items-center gap-2">
          <span className="pill-info"><Icon name="SquareTerminal" size={10} /> Console</span>
          <button
            type="button"
            className="btn-primary"
            disabled={!canStart}
            onClick={() => void startBattlegroup()}
            title={settingsBusy
              ? 'Wait for the current settings action to finish'
              : 'Start the battlegroup using DST’s existing start command'}
          >
            <Icon
              name={launchingStart || startRequested ? 'Loader2' : 'Play'}
              size={14}
              className={launchingStart || startRequested ? 'animate-spin' : ''}
            />
            {launchingStart
              ? 'Launching start…'
              : startRequested
                ? 'Starting battlegroup…'
                : 'Start Battlegroup'}
          </button>
        </div>
      </div>
  </>

  return (
    <div className={stopMessage || stopError ? '[&_[data-section-nav-id]]:scroll-mt-80' : '[&_[data-section-nav-id]]:scroll-mt-48'} onWheelCapture={event => {
      const input = event.target instanceof Element ? event.target.closest('input[type="number"], input[type="range"]') : null
      if (input instanceof HTMLInputElement && input === document.activeElement
        && input.dataset.settingsFineWheel !== 'true') input.blur()
    }}>
      {docker ? <>
        <div className="wr-heading">
          <h2>Server Settings</h2>
          <div role="region" ref={setMapActions} aria-label="Settings actions">{!mapOnly && saveButton}</div>
        </div>
        <nav className="wr-sections" aria-label="Settings sections">
          {([['maps','World Rules'], ['additional','Additional Rules'], ['client','Player Compatibility'],
            ['tools','Specialized Controls'], ['maintenance','Management & Recovery'], ['official','File Tools']] as const)
            .map(([id, label]) => <button key={id} type="button" aria-pressed={section === id || (id === 'official' && section === 'advanced')}
              disabled={applying || reviewOpen || (mapDraftDirty && id !== 'maps' && id !== 'additional')}
              onClick={() => chooseSection(id)}>{label}</button>)}
        </nav>
      </> : <>
      <PageHeader
        title="Server Settings"
        icon="ServerCog"
        description={docker ? "Saved world rules apply at the next map start." : "Configure the selected server. Review changes before applying."}
      />
      <div className="card mb-4 p-4">

        <div className="flex flex-wrap gap-2" aria-label="Settings sections">
          {([...docker ? ['maps' as const] : ['official' as const, 'advanced' as const], 'client', 'tools', 'maintenance'] as const).map(key => <button key={key} type="button" aria-pressed={section === key} disabled={applying || reviewOpen || mapDraftDirty} className={section === key ? 'btn-primary' : 'btn-secondary'} onClick={() => chooseSection(key)}>{({ maps: 'World rules', official: docker ? 'Global custom settings' : 'Official server controls', advanced: docker ? 'Global advanced settings' : 'Advanced server controls', client: 'Player compatibility', tools: 'Specialized controls', maintenance: 'Management & recovery' })[key]}</button>)}
        </div>
      </div>
      </>}
      <div hidden={docker || rules} className="mb-4 rounded-lg border border-border bg-surface p-3 text-sm" role="note">
        {section === 'client' ? <>
          <strong>{docker ? 'Instructions for every player' : "This PC's game files only"}</strong>
          <p className="mt-1 text-xs text-text-muted">{import.meta.env.VITE_DST_EDITION === 'docker' ? 'After saving server settings, share the complete instructions below. Each player edits their own Game.ini and Engine.ini while the game is closed.' : 'Changes this PC’s game files for every server you play on. Other players’ files stay unchanged.'}</p>
        </> : section === 'official' || section === 'advanced' ? <>
          <strong>Selected server's files</strong>
          <p className="mt-1 text-xs text-text-muted">{docker ? 'Save files while maps are running. Changes load at their next start.' : 'Applies to the selected server. Review & Apply shows all file changes before saving.'}</p>
        </> : <>
          <strong>{section === 'tools' ? 'Targets vary by tool' : 'Selected server management'}</strong>
          <p className="mt-1 text-xs text-text-muted">Each tool shows what it changes before you apply it.</p>
        </>}
      </div>
      <div hidden={docker && !stopError && !stopMessage} role="region" aria-label={docker ? "Save status" : "Settings actions"} className={docker ? 'fixed bottom-4 right-4 z-30 max-w-[90vw] bg-base shadow-lg' : 'sticky top-16 z-20 mb-4 flex flex-wrap items-center gap-3 rounded-lg border border-border bg-base/95 p-3 shadow-lg backdrop-blur-sm'}>
          {!docker && <>{saveButton}<span className="text-xs text-text-muted">Review changes and choose whether to start afterward. You can keep intentional local differences.</span></>}
          {stopError && (
            <div className="flex w-full min-w-0 items-start gap-2 rounded-lg border border-danger/40 bg-danger/10 p-3 text-sm text-danger" role="alert">
              <Icon name="AlertCircle" size={14} className="mt-0.5 shrink-0" /><span className="min-w-0 break-words">{stopError}</span>
            </div>
          )}
          {stopMessage && (
            <div className="flex w-full min-w-0 items-start gap-2 rounded-lg border border-success/40 bg-success/10 p-3 text-sm text-success" role="status">
              <Icon name={applying ? 'Loader2' : 'CheckCircle2'} size={14} className={applying ? 'mt-0.5 shrink-0 animate-spin' : 'mt-0.5 shrink-0'} /><span className="min-w-0 break-words">{stopMessage}</span>
            </div>
          )}
      </div>
      {!docker && <div hidden={section !== 'maintenance'}>{lifecycle}</div>}
      <SettingsApplyContext.Provider value={{ register, review: () => void review(), locked: applying || reviewOpen }}>
      <fieldset disabled={applying || reviewOpen} className="min-w-0">
      <div hidden={section !== 'maintenance'}>
        {docker ? <SettingsTools label="Management & Recovery" items={[
          {name:'Battlegroup', icon:'Power', hint:'Start or stop the entire server. Stopping disconnects players.', panel:lifecycle},
          {name:'INI backups', icon:'Archive', hint:'Review saved copies before restoring server files.', panel:<ServerIniBackups vmRunning={vmRunning} />},
          {name:'Regis tank', icon:'Droplets', hint:'Manage the server’s Regis tank setup.', panel:<RegisTankSetup vmRunning={vmRunning} stopped={fullyStopped} onBusyChange={setTankSetupBusy} />},
          {name:'Startup sync', icon:'RefreshCw', hint:'Choose how DST manages settings when the server starts.', panel:<StartupSettingsSync onBusyChange={setTankSetupBusy} />},
        ]}/> : <>
        <StartupSettingsSync onBusyChange={setTankSetupBusy} />
        <ServerIniBackups vmRunning={vmRunning} />
        <RegisTankSetup vmRunning={vmRunning} stopped={fullyStopped} onBusyChange={setTankSetupBusy} />
        </>}
      </div>
      <OfficialRetailServerSettingsCard
        vmRunning={vmRunning} showFile={!docker && section === 'official'}
        statusRefreshKey={settingsRefreshKey}
        onActionStateChange={handleSettingsActionStateChange}
      >{custom => <GameConfig embedded playerFile={playerFile} showFile={['client', 'advanced', 'tools'].includes(section)}
          section={section === 'client' ? 'client' : section === 'tools' ? 'tools' : 'advanced'}>
        {game => docker && <>
        <div hidden={section !== 'client'}>{game.panels?.players}</div>
        <div hidden={section !== 'tools'}><SettingsTools label="Specialized Controls" items={[
          {name:'Base protection', icon:'Shield', hint:'Changes database cleanup immediately.', panel:game.panels?.protection},
          {name:'Deep Desert PvP', icon:'Swords', hint:'Set combat rules by partition. Changes load at the next map start.', panel:game.panels?.pvp},
          {name:'Landclaim timer', icon:'Timer', hint:'Players may also need to update their local Game.ini.', panel:game.panels?.timer},
          {name:'Time of day', icon:'Sun', hint:'Hagga Basin and Deep Desert can follow Global or use separate clocks.', panel:game.panels?.time},
        ]}/></div>
        <div hidden={section !== 'official' && section !== 'advanced'}><SettingsTools label="File Tools" items={[
          {name:'Custom defaults', icon:'RotateCcw', hint:'UserServerCustomSettings.ini supplies Global defaults for each rule a map inherits. Draft the defaults, review World Rules and Additional Rules, then save.', panel:<div className="flex flex-wrap gap-2">
            <button type="button" className="btn-secondary" disabled={custom.busy || !!custom.dirty.length} onClick={custom.defaults}>Draft global defaults</button>
            <button type="button" className="btn-secondary" disabled={custom.busy || !!custom.dirty.length} onClick={custom.refresh}>Refresh custom file</button>
            {!!custom.dirty.length && <button type="button" className="btn-secondary" onClick={custom.discard}>Discard custom edits</button>}
          </div>},
          {name:'Game & Engine files', icon:'Files', hint:'UserGame.ini sets gameplay rules. UserEngine.ini supplies engine and startup overrides. Edit these global values in Additional Rules.', panel:game.panels?.files},
          {name:'Battlegroup name', icon:'Pencil', hint:'Rename the battlegroup shown in the server browser.', panel:game.panels?.name},
          ...game.schema.filter(group => ['Server Identity','Network'].includes(group.category)).flatMap(group =>
            group.fields.map(field => ({name:field.label, icon:'Settings', hint:field.help ?? group.category,
              panel:<fieldset disabled={!game.ready}>{field.key === 'Bgd.ServerLoginPassword'
                ? <input type="password" aria-label={field.label} autoComplete="new-password" className="map-management-input"
                    value={game.values[field.key] ?? ''} onChange={e => game.change(field.key,e.target.value,e.target.value === '')} />
                : game.complex(field)}</fieldset>}))),
        ]}/></div>
        {rules && <PerMapSettings actions={mapActions} onDirtyChange={setMapDraftDirty}
          initialTarget={mapTarget} onTargetChange={setMapTarget} scopeLocked={summary.changes.length > 0}>
          {map => <GameplaySettings onPlayerFile={file => { chooseSection('client'); setPlayerFile(file) }} world={section === 'maps'} onWorld={world => chooseSection(world ? 'maps' : 'additional')} view={ruleView} custom={custom} game={game} map={map} />}
        </PerMapSettings>}
        </>}
      </GameConfig>}</OfficialRetailServerSettingsCard>
      </fieldset>
      </SettingsApplyContext.Provider>
      {reviewOpen && <ConfirmationModal title={summary.changes.length ? 'Review server settings' : 'Apply saved server settings'} description={managed ? 'DST will stop every map, save only the reviewed changes, and prepare the required server configuration. Connected players will disconnect.' : 'DST management is off. This saves files only, after stopping the battlegroup; it does not restore deployment or startup injections.'} confirmLabel={managed && startAfterApply ? (summary.changes.length ? 'Save & start battlegroup' : 'Apply saved settings & start battlegroup') : 'Save files; leave stopped'} onCancel={() => setReviewOpen(false)} onConfirm={() => void applyReviewed()}>
        <div className="space-y-3 text-sm">
          {summary.changes.length === 0 && <p>{managed ? 'The server files are already saved. This applies that saved configuration, including changes saved by specialized controls such as the land-claim timer.' : 'There are no new field edits to save. Existing server files remain in place; deployment is under your manual control.'}</p>}
          {summary.changes.map((change, index) => <div key={index} className="border-b border-border pb-2"><strong>{change.label}</strong><div className="text-xs text-text-muted">{change.target}</div><div className="break-all font-mono text-xs">{change.before || '(unset)'} → {change.after || '(unset)'}</div></div>)}
          {managed && <label className="flex gap-2"><input type="checkbox" checked={startAfterApply} onChange={e => setStartAfterApply(e.target.checked)} />Start afterward and deploy saved server settings</label>}
          <p className="text-xs text-text-muted">Unchanged values and other players’ files are preserved.</p>
        </div>
      </ConfirmationModal>}
    </div>
  )
}
