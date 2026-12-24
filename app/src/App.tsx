// App.tsx — shell principal : routing, TitleBar, Sidebar, StatusBar.

import { useEffect, useRef, useState } from 'react'
import { StartPageRedirect, WorkProfileProvider, useWorkProfile } from './WorkProfileContext'
import { actionLabel, eventBody, notificationReason, REASON_LABEL, REASON_LABEL_EN } from './lib/activityNotify'
import { useProject } from './ProjectContext'
import { WorkProfileDialog } from './components/shared/WorkProfileDialog'
import { WelcomeDialog } from './components/shared/WelcomeDialog'
import { HashRouter, Navigate, Route, Routes, useNavigate } from 'react-router-dom'
import { TitleBar }  from './components/shared/TitleBar'
import { Sidebar }   from './components/shared/Sidebar'
import { StatusBar } from './components/shared/StatusBar'
import { BackendBanner } from './components/shared/BackendBanner'
import { BrokenModulesBanner } from './components/shared/BrokenModulesBanner'
import { useBackendStatus } from './hooks/useBackendStatus'
import { useDccStatus }  from './hooks/useDccStatus'
import { useActivity }   from './hooks/useActivity'
import { SupEntryBanner } from './components/shared/SupEntryBanner'
import { HoudiniBackupsReminder } from './components/shared/HoudiniBackupsReminder'
import { FeedsProvider, useActivityFeed, useMentionsFeed } from './hooks/useFeeds'
import { useSettings }   from './hooks/useSettings'
import { Hub }           from './pages/Hub'
import { PageErrorBoundary } from './components/shared/PageErrorBoundary'
import { Publisher }     from './pages/Publisher'
import { ActionPublish } from './pages/ActionPublish'
import { FlowEditor }    from './pages/flow_editor/FlowEditor'
import { ToolPage }      from './pages/tool_pages/ToolPage'
import { PageBuilder }   from './pages/tool_pages/PageBuilder'
import { Projects }      from './pages/Projects'
import { ShelfManager }  from './pages/ShelfManager'
import { UsdPage }       from './pages/usd/UsdPage'
import { AssemblyPage }  from './pages/usd/AssemblyTab'
import { Production }    from './pages/Production/Production'
import { Calendar }      from './pages/Calendar'
import { Render }        from './pages/Render'
import { SettingsPage } from './pages/settings/SettingsPage'
import { FirstLaunch }   from './pages/FirstLaunch'
import { Login }         from './pages/Login'
import type { Settings } from './types'
import { applyAccentPreset, followAccentFromOtherWindows } from './lib/accentPresets'
import { useI18n, useTr } from './i18n'
import { Toaster, toast } from 'sonner'

// Watches the current user's unread @mentions and pops a floating toast
// (bottom-right) whenever a NEW one arrives. Silent on first load so it never
// replays the backlog. Must live inside the router (uses navigate).
function MentionWatcher() {
  const { tr } = useTr()
  const navigate = useNavigate()
  const { mentions, loaded } = useMentionsFeed()
  const { prefs } = useWorkProfile()
  const enabled = useRef(prefs.notifyMention)
  enabled.current = prefs.notifyMention
  const seen = useRef<Set<string> | null>(null)
  useEffect(() => {
    if (!loaded) return
    // First real snapshot seeds `seen` silently so the backlog isn't replayed.
    if (seen.current === null) { seen.current = new Set(mentions.map(m => m.id)); return }
    for (const m of mentions) {
      if (seen.current.has(m.id)) continue
      seen.current.add(m.id)
      if (m.read) continue   // already-read history that scrolled in — don't toast
      if (!enabled.current) continue   // turned off in the work profile (ADR 0043)
      toast(tr(`${m.from_user} t'a mentionné`, `${m.from_user} mentioned you`), {
        description: m.text,
        position: 'bottom-right',
        duration: 6000,
        action: { label: tr('Voir', 'View'), onClick: () => navigate('/') },
      })
      // Native Windows notification (bottom-right + system sound), even when
      // FLUX isn't the focused window.
      void window.electronAPI?.showNotification?.(tr(`${m.from_user} t'a mentionné`, `${m.from_user} mentioned you`), m.text)
    }
  }, [mentions, loaded, navigate])
  return null
}

// Pops a floating toast + native notification for every NEW event of the active
// project's personal feed (retake 04): the backend already says why an event
// concerns the artist (followed shot, favorite task, assigned task); the work
// profile adds publishes / comments / errors of other artists (ADR 0043).
// Silent on the first snapshot of a project so its backlog isn't replayed.
function FavoriteWatcher() {
  const { tr } = useTr()
  const { events, loaded, project: feedProject } = useActivityFeed()
  const { prefs } = useWorkProfile()
  const { project } = useProject()
  const { settings } = useSettings()
  const seen = useRef<{ project: string; ids: Set<string> } | null>(null)
  const ctxRef = useRef({ prefs, project, username: settings?.username ?? '' })
  ctxRef.current = { prefs, project, username: settings?.username ?? '' }
  useEffect(() => {
    if (!loaded) return
    // First snapshot of a project seeds `seen` silently so the backlog isn't replayed.
    if (seen.current === null || seen.current.project !== feedProject) {
      seen.current = { project: feedProject, ids: new Set(events.map(e => e.id)) }
      return
    }
    for (const e of events) {
      if (seen.current.ids.has(e.id)) continue
      seen.current.ids.add(e.id)
      if (!e.file || !e.project) continue
      const reason = notificationReason(e, { ...ctxRef.current, followed: !!e.reason })
      if (!reason) continue
      const why = e.reason ? tr(REASON_LABEL[e.reason], REASON_LABEL_EN[e.reason]) : ''
      const title = reason === 'followed'
        ? `${e.user} · ${tr(...actionLabel(e.action))} · ${why}`
        : reason === 'error' ? tr(`${e.user} · erreur`, `${e.user} · error`) : `${e.user} · ${tr(...actionLabel(e.action))}`
      const body  = eventBody(e)
      toast(title, {
        description: body,
        position: 'bottom-right',
        duration: 6000,
        action: { label: tr('Voir', 'View'), onClick: () => window.dispatchEvent(new Event('flux:open-activity')) },
      })
      void window.electronAPI?.showNotification?.(title, body)
    }
  }, [events, loaded, feedProject])
  return null
}

// Inner shell — only mounted after first-launch wizard completes.
// Hooks that poll the backend (useActivity, useDccStatus) live here so they
// never fire while FLUX_ROOT is unset, which would cause backend 500s.
// A page dragged out of the main window (U4): no sidebar, no status bar, no
// notification watchers (the main window already shows them).
const DETACHED = new URLSearchParams(window.location.search).get('detached') === '1'

function AppShell({ settings }: { settings: Settings }) {
  const dccStatus          = useDccStatus()
  const { unreadCount }    = useActivity()
  const [showLogin, setShowLogin]         = useState(false)
  // A click on a toast closes it right away (toasts stay at the top, never in the way for long).
  useEffect(() => {
    const onClick = (e: MouseEvent) => {
      const el = (e.target as HTMLElement | null)?.closest('[data-sonner-toast]')
      if (!el || (e.target as HTMLElement).closest('button')) return
      toast.dismiss()
    }
    document.addEventListener('click', onClick)
    return () => document.removeEventListener('click', onClick)
  }, [])

  return (
    <HashRouter>
      <WorkProfileProvider>
      {!DETACHED && <StartPageRedirect />}
      {/* Detached windows are frameless: a dark edge sets them apart from the main window under them. */}
      <div className="flex flex-col h-screen overflow-hidden" style={{ backgroundColor: 'var(--color-bg)', ...(DETACHED ? { border: '2px solid #000', borderTop: 'none' } : {}) }}>
        {showLogin && <Login onDone={() => setShowLogin(false)} />}

        <TitleBar
          username={settings?.username ?? null}
          unreadCount={unreadCount}
          onUserChange={() => setShowLogin(true)}
        />

        <BackendBanner />
        <BrokenModulesBanner />
        {!DETACHED && settings?.sup_entry && <SupEntryBanner entry={settings.sup_entry} />}

        <div className="flex flex-1 min-h-0">
          {!DETACHED && <Sidebar dccStatus={dccStatus} />}

          <main className="flex-1 min-h-0 overflow-hidden" style={{ display: 'flex', flexDirection: 'column', background: 'var(--paper)' }}>
            <PageErrorBoundary>
            <Routes>
              <Route path="/"          element={<Hub />} />
              <Route path="/publisher" element={<Publisher />} />
              <Route path="/action-publish" element={<ActionPublish />} />
              {/* Flows editor (P0); the old YAML action editor stays reachable until P8. */}
              <Route path="/action-graph" element={<FlowEditor />} />
              {/* TOOL pages (Flows P7, 04 §6); /tool/:id/edit = the page editor. */}
              <Route path="/tool" element={<ToolPage />} />
              <Route path="/tool/:id/edit" element={<PageBuilder />} />
              <Route path="/activity"  element={<Navigate to="/" replace />} />
              <Route path="/projects"  element={<Projects />} />
              <Route path="/shelf"     element={<ShelfManager />} />
              <Route path="/usd"       element={<UsdPage />} />
              <Route path="/usd-assembly" element={<AssemblyPage />} />
              {/* Template Editor and Disk live in Settings > Avance (retake 06); old links redirect. */}
              <Route path="/templates" element={<Navigate to="/settings?tab=advanced&sub=templates" replace />} />
              <Route path="/production" element={<Production />} />
              <Route path="/calendar"  element={<Calendar />} />
              <Route path="/render"    element={<Render />} />
              <Route path="/settings"  element={<SettingsPage />} />
              <Route path="/advanced"  element={<Navigate to="/settings?tab=advanced" replace />} />
              <Route path="/disk"      element={<Navigate to="/settings?tab=advanced&sub=disk" replace />} />
            </Routes>
            </PageErrorBoundary>
          </main>
        </div>

        {!DETACHED && <StatusBar dccStatus={dccStatus} />}
        {!DETACHED && <MentionWatcher />}
        {!DETACHED && <FavoriteWatcher />}
        {!DETACHED && <HoudiniBackupsReminder />}
        <WorkProfileDialog />
        {!DETACHED && <WelcomeDialog />}
      </div>
      <Toaster
        position="top-center"
        theme="dark"
        visibleToasts={3}
        gap={6}
        offset={14}
        toastOptions={{
          duration: 2500,
          style: {
            width: 'auto', maxWidth: 320, minHeight: 0,
            padding: '7px 11px', gap: 6, borderRadius: 6,
            background: 'var(--paper-2)',
            color: 'var(--ink)',
            border: '1px solid var(--rule-2)',
            fontFamily: 'var(--sans)',
            fontSize: 11,
            boxShadow: 'var(--shadow-sm)',
          },
          classNames: {
            success: 'flux-toast-ok',
            warning: 'flux-toast-warn',
            error:   'flux-toast-err',
          },
        }}
      />
      </WorkProfileProvider>
    </HashRouter>
  )
}

// Full-screen reconnect state, shown when settings can't load because the backend
// is not reachable. Auto-recovers: useBackendStatus dispatches 'flux:refresh' on
// 'ready', which makes useSettings re-fetch and this screen unmount.
function BackendDownScreen() {
  const { t } = useI18n()
  const { status, restart } = useBackendStatus()
  const reconnecting = status === 'starting' || status === 'retrying'
  return (
    <div className="flex flex-col items-center justify-center h-screen gap-3" style={{ backgroundColor: 'var(--color-bg)' }}>
      <span className="text-sm" style={{ color: reconnecting ? 'var(--ink, #cac8c5)' : '#e0836f' }}>
        {reconnecting ? t('backend.retrying') : t('backend.down')}
      </span>
      <span className="text-xs text-gray-500" style={{ maxWidth: 440, textAlign: 'center', lineHeight: 1.5 }}>
        {t('backend.downHint')}
      </span>
      <button
        onClick={restart}
        style={{
          display: 'inline-flex', alignItems: 'center', gap: 6, marginTop: 4,
          padding: '6px 14px', borderRadius: 6, cursor: 'pointer',
          background: 'var(--paper-2, #1b1a18)', color: 'var(--ink, #cac8c5)',
          border: '1px solid var(--rule-2, #2a2826)', fontFamily: 'var(--sans)', fontSize: 12,
        }}
      >
        {t('backend.retry')}
      </button>
      <span className="text-xs text-gray-600">Ctrl+Shift+I · DevTools · %APPDATA%\Flux\logs\</span>
    </div>
  )
}

export function App() {
  const { tr } = useTr()
  const { settings, loading } = useSettings()
  // Apply theme CSS vars from settings
  useEffect(() => {
    if (!settings?.theme) return
    const root = document.documentElement
    root.style.setProperty('--color-bg',      settings.theme.bg)
    root.style.setProperty('--color-surface', settings.theme.surface)
    root.style.setProperty('--color-fg',      settings.theme.fg)
    root.style.setProperty('--color-accent',  settings.theme.accent)
    // Restore accent preset (stored as preset key, e.g. "blue")
    applyAccentPreset(settings.theme.accent)
  }, [settings])
  // Accent changed in another window (e.g. main window while the Tractor window is open).
  useEffect(() => followAccentFromOtherWindows(), [])

  if (loading) {
    return (
      <div className="flex items-center justify-center h-screen" style={{ backgroundColor: 'var(--color-bg)' }}>
        <span className="text-sm text-gray-500">{tr('Chargement…', 'Loading…')}</span>
      </div>
    )
  }

  // Backend injoignable : écran de reconnexion piloté par le statut du shell.
  // Le hook redéclenche un refresh dès que le backend revient (recovery auto),
  // donc cet écran se referme tout seul sans relancer FLUX.
  if (!settings) {
    return <BackendDownScreen />
  }

  // Premier lancement — pas de workspace configuré
  if (settings.first_launch) {
    return <FirstLaunch />
  }

  return (
    <FeedsProvider>
      <AppShell settings={settings} />
    </FeedsProvider>
  )
}
