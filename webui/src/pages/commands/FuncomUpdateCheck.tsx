import { useEffect, useState } from 'react'
import { ApiError } from '../../api/client'
import { checkFuncomUpdate, getRestartSchedule, type FuncomUpdateResult, type RestartSchedule } from '../../api/restartSchedule'
import { Icon } from '../../components/Icon'

function savedUpdateCheck(s: RestartSchedule | null, previousCheckedAt: string): FuncomUpdateResult | null {
  if (!s?.updateCheckedAt || !s.installedBuild || !s.latestBuild) return null
  if (previousCheckedAt && !(Date.parse(s.updateCheckedAt) > Date.parse(previousCheckedAt))) return null
  return {
    ok: true, available: s.updateAvailable, installedBuild: s.installedBuild,
    latestBuild: s.latestBuild, checkedAt: s.updateCheckedAt,
    message: s.updateAvailable
      ? 'Funcom server update available (installed ' + s.installedBuild + ', latest ' + s.latestBuild + ').'
      : 'Server is up to date (build ' + s.installedBuild + ').',
  }
}

// Steam and the metadata fallback can together outlast a browser response.
// Read the saved result without issuing a duplicate check.
async function recoverDockerUpdateCheck(previousCheckedAt: string): Promise<FuncomUpdateResult | null> {
  const deadline = Date.now() + 55_000
  while (Date.now() < deadline) {
    try {
      const result = savedUpdateCheck(await getRestartSchedule(AbortSignal.timeout(3000)), previousCheckedAt)
      if (result) return result
    } catch { /* the saved result may still be arriving */ }
    await new Promise(resolve => window.setTimeout(resolve, 1500))
  }
  return null
}

export function FuncomUpdateCheck({ disabled, onChecked }: { disabled: boolean; onChecked: () => void }) {
  const [checking, setChecking] = useState(false)
  const [result, setResult] = useState<FuncomUpdateResult | null>(null)
  const [failure, setFailure] = useState('')
  const [waitingAfter, setWaitingAfter] = useState<string | null>(null)

  useEffect(() => {
    if (waitingAfter === null) return
    let cancelled = false
    const timer = window.setInterval(async () => {
      try {
        const saved = savedUpdateCheck(await getRestartSchedule(AbortSignal.timeout(3000)), waitingAfter)
        if (!saved || cancelled) return
        setResult(saved)
        setWaitingAfter(null)
        onChecked()
      } catch { /* the saved result may still be arriving */ }
    }, 10_000)
    return () => { cancelled = true; window.clearInterval(timer) }
  }, [waitingAfter, onChecked])

  async function runCheck() {
    setChecking(true)
    setResult(null)
    setFailure('')
    setWaitingAfter(null)
    try {
      const previous = await getRestartSchedule(AbortSignal.timeout(3000))
      let checked: FuncomUpdateResult | null
      try {
        checked = await checkFuncomUpdate(false)
      } catch (error) {
        if (error instanceof ApiError) throw error
        checked = await recoverDockerUpdateCheck(previous.updateCheckedAt)
      }
      if (checked) {
        setResult(checked)
        onChecked()
      } else setWaitingAfter(previous.updateCheckedAt)
    } catch (error) {
      setFailure(error instanceof ApiError ? error.message : 'Update check failed.')
    } finally {
      setChecking(false)
    }
  }

  return (
    <>
      {(failure || result || waitingAfter !== null) && (
        <div className="basis-full min-w-0 wrap-anywhere text-xs">
          {failure && <p role="alert" className="text-danger">{failure}</p>}
          {result && <p role="status" className={result.available ? 'text-warning' : 'text-success'}>{result.message}</p>}
          {waitingAfter !== null && <p role="status" className="text-text-muted">Waiting for the saved update check result.</p>}
        </div>
      )}
      <button type="button" className="btn-secondary" disabled={disabled || checking} onClick={() => { void runCheck() }}>
        <Icon name="RefreshCw" size={14} className={checking ? 'animate-spin' : ''} />
        {checking ? 'Checking…' : 'Check for server update'}
      </button>
    </>
  )
}
