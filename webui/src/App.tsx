import { lazy, Suspense, useEffect, useState, type ReactNode } from 'react'
import { Routes, Route, Navigate, useLocation } from './router'
import WidgetMode from './pages/WidgetMode'
import { AppShell } from './layout/AppShell'
import { PageStub } from './pages/PageStub'
import { StatusProvider } from './hooks/useStatus'
import { isLocalViewer, isWindowsViewer } from './util/viewer'
import { api } from './api/client'
import { ReconnectOverlay } from './components/ReconnectOverlay'
import { PageErrorBoundary } from './components/PageErrorBoundary'
import { DataState } from './components/platform/DataState'
import { usePortalAccess } from './auth/portalAccess'
import { WORKSPACE_MANIFEST } from './platform/workspaces'
import { COMPATIBILITY_REDIRECTS, LEGACY_ROUTE_MANIFEST, type RouteAccess } from './platform/routes'
import { GameplayAdminShell } from './components/platform/GameplayAdminShell'
import type { GameplaySectionId } from './platform/gameplay'
import { InstallationProvider, isSoloDestination, useSoloInstallation } from './hooks/useInstallationMode'
import { SettingsApplyProgress } from './components/SettingsApplyProgress'

const RetainedMap = lazy(() => import('./pages/workspaces/MapWorkspace'))

const WORKSPACE_ROUTES = WORKSPACE_MANIFEST.map(workspace => ({
  ...workspace,
  Component: lazy(import.meta.env.VITE_DST_EDITION === 'docker' && workspace.id === 'settings'
    ? () => import('./pages/docker/DockerSettingsPage')
    : workspace.load),
}))

const LEGACY_ROUTES = LEGACY_ROUTE_MANIFEST
  .filter(route => import.meta.env.VITE_DST_EDITION !== 'docker' || !['/solo', '/sietches'].includes(route.path))
  .map(route => ({
  ...route,
  Component: lazy(import.meta.env.VITE_DST_EDITION === 'docker' && route.path === '/setup'
    ? () => import('./pages/docker/DockerSetupPage')
    : route.load),
}))

function Boundary({ name, children }: { name: string; children: ReactNode }) {
  return <PageErrorBoundary pageName={name}>{children}</PageErrorBoundary>
}

function LazyPage({ name, children }: { name: string; children: ReactNode }) {
  return (
    <Boundary name={name}>
      <Suspense fallback={<DataState state="loading" title={`Loading ${name}…`} />}>
        {children}
      </Suspense>
    </Boundary>
  )
}

function canAccessRoute(
  access: RouteAccess,
  canAccessOwnerSurfaces: boolean,
  canAccessSetup: boolean,
) {
  if (access === 'owner') return canAccessOwnerSurfaces
  if (access === 'local') return isLocalViewer()
  if (access === 'local-windows') return isLocalViewer() && isWindowsViewer()
  if (access === 'setup') return canAccessSetup
  return true
}

function InstalledApp() {
  const { pathname } = useLocation()
  const soloOnly = useSoloInstallation()
  const { canAccessOwnerSurfaces, canAccessSetup } = usePortalAccess()
  const usesRetainedMap = import.meta.env.VITE_DST_EDITION === 'docker' && !soloOnly
  const mapVisible = usesRetainedMap && pathname === '/map'
  const [mapVisited, setMapVisited] = useState(false)

  useEffect(() => {
    if (mapVisible) setMapVisited(true)
  }, [mapVisible])

  useEffect(() => {
    const inShell = !!(window as unknown as { chrome?: { webview?: unknown } }).chrome?.webview
    if (!inShell && isLocalViewer()) {
      api('/api/portal/checkin', { method: 'POST' }).catch(() => { /* best effort */ })
    }
  }, [])

  if (soloOnly && !isLocalViewer()) return <p>Solo Mode is available on the PC where DST is installed.</p>
  // Widget mode belongs to this viewer only. The backend stays available to
  // authenticated remote sessions, which drive their own on-demand work.
  if (pathname === '/widget' && import.meta.env.VITE_DST_EDITION === 'docker') return <Navigate to="/" replace />
  if (pathname === '/widget' && isLocalViewer()) return <><SettingsApplyProgress /><WidgetMode soloOnly={soloOnly} /></>

  return (
    <StatusProvider>
      <ReconnectOverlay />
      {/* Keep the loaded Atlas iframe attached when the route switch changes pages. */}
      <AppShell retainedMap={usesRetainedMap && (mapVisible || mapVisited) ? (
        <LazyPage name="Map"><RetainedMap active={mapVisible} /></LazyPage>
      ) : undefined}>
        {!mapVisible && <Routes>
          {import.meta.env.VITE_DST_EDITION === 'docker' && <Route path="/solo" element={<Navigate to="/" replace />} />}
          {import.meta.env.VITE_DST_EDITION === 'docker' && <Route path="/sietches" element={<Navigate to="/map?view=lifecycle" replace />} />}
          {COMPATIBILITY_REDIRECTS.map(route => (
            <Route
              key={route.from}
              path={route.from}
              element={<Navigate to={route.to} replace preserveLocation />}
            />
          ))}
          {WORKSPACE_ROUTES.map(({ id, path, label, visibility, domain, Component }) => (
            <Route
              key={id}
              path={path}
              element={
                soloOnly && !isSoloDestination(path)
                  ? <Navigate to="/solo" replace />
                  : visibility === 'owner' && !canAccessOwnerSurfaces
                  ? <Navigate to="/" replace />
                  : (
                      <LazyPage name={label}>
                        {domain === 'gameplay-admin'
                          ? (
                              <GameplayAdminShell activeSection={id as GameplaySectionId}>
                                <Component />
                              </GameplayAdminShell>
                            )
                          : <Component />}
                      </LazyPage>
                    )
              }
            />
          ))}
          {LEGACY_ROUTES.map(({ path, label, access, Component }) => (
            <Route
              key={path}
              path={path}
              element={
                soloOnly && !isSoloDestination(path)
                  ? <Navigate to="/solo" replace />
                  : canAccessRoute(access, canAccessOwnerSurfaces, canAccessSetup)
                  ? <LazyPage name={label}><Component /></LazyPage>
                  : <Navigate to="/" replace />
              }
            />
          ))}
          <Route
            path="*"
            element={<PageStub title="Not Found" icon="HelpCircle" description="No page at that path." phase="—" />}
          />
        </Routes>}
      </AppShell>
    </StatusProvider>
  )
}

export default function App() {
  return <InstallationProvider><InstalledApp /></InstallationProvider>
}
