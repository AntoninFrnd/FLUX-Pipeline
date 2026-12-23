import { useState, useEffect, useRef, useCallback } from 'react'
import { useNavigate, useLocation } from 'react-router-dom'
import { toast } from 'sonner'
import {
  Home, Upload, Layers,
  BookOpen, FolderOpen,
  ChevronDown, ChevronRight,
  Play, Settings, Loader, Search, Plug, ArrowDownToLine, FilePlus2, Unplug,
  ClipboardList, AlertTriangle, Check, X, CalendarDays, Pin, UserRound, RefreshCw, ServerCog, Wrench,
  Box, Clapperboard,
} from 'lucide-react'
import type { DccStatusMap, Preset } from '../../types'
import { api, type LaunchResult } from '../../api/client'
import { useActiveInstances } from '../../hooks/useActiveInstances'
import { useVisibleDccs } from '../../hooks/useVisibleDccs'
import { DCC_STATUS_KEYS, SOFTWARE } from '../../lib/dccs'
import { useMentions } from '../../hooks/useMentions'
import { useProject } from '../../ProjectContext'
import { usePageList } from '../../hooks/usePages'
import { useI18n, useTr } from '../../i18n'
import { trNow } from '../../pages/folder_manager/shared'
import { DccLogo } from './DccLogo'
import * as Menu from '@radix-ui/react-dropdown-menu'
import { openWorkProfile } from './WorkProfileDialog'
import { detachIfOutside, NavRail, type RailItem } from './NavRail'
import { useNavRail } from '../../hooks/useNavRail'

interface Props {
  dccStatus: DccStatusMap
}


function dccDot(status: DccStatusMap, key: string): string {
  const entry = status[DCC_STATUS_KEYS[key] ?? key]
  if (!entry) return ''
  return entry.connected ? 'ok' : ''
}

function NavItem({ icon: Icon, label, active, indent = false, notif = 0, notifRed = false, onClick, route }: {
  icon: React.ElementType; label: string; active?: boolean; indent?: boolean; notif?: number; notifRed?: boolean; onClick?: () => void
  route?: string
}) {
  const { tr } = useTr()
  const detachable = !!route && !!window.electronAPI?.detachPage
  return (
    <div
      className={`nav${active ? ' active' : ''}`}
      style={indent ? { paddingLeft: 24 } : {}}
      onClick={onClick}
      draggable={detachable}
      onDragStart={detachable ? (e => { e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', route!) }) : undefined}
      onDragEnd={detachable ? (e => detachIfOutside(e, route!)) : undefined}
      onContextMenu={detachable ? (e => { e.preventDefault(); window.electronAPI?.detachPage?.(route!) }) : undefined}
      title={detachable ? tr('Glisser hors de la fenetre ou clic droit : ouvrir dans une fenetre', 'Drag out of the window or right-click: open in its own window') : undefined}
    >
      <span className="glyph"><Icon size={13} strokeWidth={1.75} /></span>
      <span style={{ flex: 1 }}>{label}</span>
      {notif > 0 && (
        <span style={{
          minWidth: 17, height: 17, padding: '0 4px', borderRadius: 6,
          // Red badge for @mentions, accent badge for regular notifications.
          background: notifRed ? 'color-mix(in oklch, var(--err) 18%, transparent)' : 'var(--accent-soft)',
          border: '1px solid ' + (notifRed ? 'var(--err)' : 'var(--rule-3)'),
          color: notifRed ? 'var(--err)' : 'var(--accent-hi)',
          fontFamily: 'var(--sans)', fontSize: 10, fontWeight: 600,
          display: 'inline-flex', alignItems: 'center', justifyContent: 'center',
          boxShadow: 'var(--shadow-xs)',
        }}>{notif}</span>
      )}
    </div>
  )
}

function NavGroup({ title, children, defaultOpen = true }: {
  title: string; children: React.ReactNode; defaultOpen?: boolean
}) {
  const { tr } = useTr()
  // Collapsed state is per-group and persisted so it survives navigation/reload.
  const lsKey = `flux.sidebar.group.${title}`
  const [open, setOpen] = useState<boolean>(() => {
    try {
      const v = localStorage.getItem(lsKey)
      if (v === 'open') return true
      if (v === 'closed') return false
    } catch { /* blocked storage */ }
    return defaultOpen
  })

  const toggle = () => {
    setOpen(prev => {
      const next = !prev
      try { localStorage.setItem(lsKey, next ? 'open' : 'closed') } catch { /* blocked */ }
      return next
    })
  }

  return (
    <div style={{ marginTop: 4 }}>
      <div
        onClick={toggle}
        style={{ display: 'flex', alignItems: 'center', gap: 6, padding: '8px 12px 3px', cursor: 'pointer', userSelect: 'none' }}
        title={open ? tr('Replier', 'Collapse') : tr('Déplier', 'Expand')}
      >
        <div className="cap" style={{ flex: 1 }}>{title}</div>
        {open
          ? <ChevronDown size={10} strokeWidth={2} color="var(--ink-4)" />
          : <ChevronRight size={10} strokeWidth={2} color="var(--ink-4)" />
        }
      </div>
      {open && children}
    </div>
  )
}

const LS_PRODUCTION_PINNED = 'flux.sidebar.productionPinned'

export function Sidebar({ dccStatus }: Props) {
  const navigate = useNavigate()
  const { pathname, search } = useLocation()
  const [productionExpanded, setProductionExpanded] = useState(false)
  // Retake B1 (2026-10-09): pin only on Production, persisted per machine.
  const [productionPinned, setProductionPinned] = useState<boolean>(() => {
    try { return localStorage.getItem(LS_PRODUCTION_PINNED) === '1' } catch { return false }
  })
  const toggleProductionPinned = () => {
    setProductionPinned(prev => {
      const next = !prev
      try { localStorage.setItem(LS_PRODUCTION_PINNED, next ? '1' : '0') } catch { /* storage unavailable */ }
      return next
    })
  }
  const openingProduction = useRef(false)
  useEffect(() => {
    if (openingProduction.current) { openingProduction.current = false; return }
    // Unpinned: the group closes when leaving Production, never when moving inside it (Assets / Shots).
    if (!productionPinned && pathname !== '/production') setProductionExpanded(false)
  }, [pathname, search, productionPinned])
  const productionMode = new URLSearchParams(search).get('mode') ?? localStorage.getItem('flux.production.mode') ?? 'shot'
  const { unreadMentions } = useMentions()
  const { t } = useI18n()
  const { tr } = useTr()
  const { isVisible: isDccEnabled } = useVisibleDccs()
  const [railEnabled] = useNavRail()
  const [launcherMenu, setLauncherMenu] = useState<{ soft: string; x: number; y: number } | null>(null)
  const [launching, setLaunching]             = useState<Set<string>>(new Set())
  const [dccPaths, setDccPaths]               = useState<Record<string, string>>({})
  const [findingAll, setFindingAll]           = useState(false)
  const [findResult, setFindResult]           = useState<Record<string, boolean | null>>({})
  const [autostartInstalled, setAutostartInstalled] = useState<Record<string, boolean>>({})
  const [autostartLoading, setAutostartLoading]     = useState<Set<string>>(new Set())
  const [reapingMaya, setReapingMaya]               = useState(false)
  const [houdiniServerOk, setHoudiniServerOk]       = useState<boolean | null>(null)
  const [zbrushServerOk,  setZbrushServerOk]        = useState<boolean | null>(null)
  const [mayaServerOk,    setMayaServerOk]          = useState<boolean | null>(null)
  const [nukeServerOk,    setNukeServerOk]          = useState<boolean | null>(null)
  const [painterServerOk, setPainterServerOk]       = useState<boolean | null>(null)
  const [mariServerOk,    setMariServerOk]          = useState<boolean | null>(null)
  const [designerServerOk, setDesignerServerOk]     = useState<boolean | null>(null)
  const [marvelousServerOk, setMarvelousServerOk]   = useState<boolean | null>(null)
  const [unrealServerOk,  setUnrealServerOk]        = useState<boolean | null>(null)
  const [unrealBusy,      setUnrealBusy]            = useState(false)
  // Photoshop (COM, no plugin): reason drives the row control state.
  const [psReason, setPsReason]                     = useState<'ok' | 'lib_missing' | 'not_running' | null>(null)
  const [psBusy,   setPsBusy]                        = useState(false)

  // New Scene: the active project's presets drive the per-soft menu + button colour.
  const { project: activeProject } = useProject()
  const { list: toolPages } = usePageList(activeProject)
  const toolVisible = !!toolPages && (toolPages.pages.some(p => !p.shadowed) || toolPages.can_edit.team || toolPages.can_edit.project)
  const [presets, setPresets] = useState<Preset[]>([])

  // Multi-instance (cluster C): which instance each DCC targets, chosen in the launcher menu.
  const { activePort, setActivePort, disconnect, isDisconnected } = useActiveInstances(dccStatus)

  // Close an instance: normal close first (the DCC may ask to save); if it stays,
  // the toast offers "Forcer" (kill, unsaved work lost).
  const closeInstance = useCallback(async (statusKey: string, name: string, port: number, force = false) => {
    const label = `${name} :${port}`
    try {
      const r = await api.closeDccInstance(statusKey, port, force)
      if (r.closed) { toast.success(`${label} ${trNow('ferme', 'closed')}`); return }
      if (r.needs_force) {
        toast.warning(trNow(`${label} ne s'est pas ferme`, `${label} did not close`), {
          description: trNow("Une fenetre d'enregistrement est peut-etre ouverte dans le logiciel, ou la session n'a pas de fenetre. "
            + 'Forcer ferme sans enregistrer.', 'A save dialog may be open in the software, or the session has no window. Force quit without saving.'),
          duration: 12000,
          action: { label: trNow('Forcer', 'Force'), onClick: () => { void closeInstance(statusKey, name, port, true) } },
        })
        return
      }
      toast.error(r.message, { duration: 8000 })
    } catch (e) {
      toast.error(`${trNow(`Fermeture de ${label} :`, `Closing ${label}:`)} ${e instanceof Error ? e.message : String(e)}`, { duration: 8000 })
    }
  }, [])

  // Load the active project's presets (for button colour + menu), refresh on edits.
  useEffect(() => {
    if (!activeProject) { setPresets([]); return }
    let alive = true
    const loadPresets = () => {
      api.listPresets(activeProject, true)
        .then(d => { if (alive) setPresets(d.presets) })
        .catch(() => { if (alive) setPresets([]) })
    }
    loadPresets()
    const onRefresh = () => loadPresets()
    window.addEventListener('flux:refresh', onRefresh)
    return () => { alive = false; window.removeEventListener('flux:refresh', onRefresh) }
  }, [activeProject])

  useEffect(() => {
    api.getSettings().then(s => setDccPaths(s.dcc_paths ?? {})).catch(() => {})
    api.getDccAutostart('houdini').then(r => {
      setAutostartInstalled(prev => ({ ...prev, houdini: r.installed }))
      if (r.installed) {
        api.pingDcc('houdini').then(p => setHoudiniServerOk(p.connected)).catch(() => setHoudiniServerOk(false))
      }
    }).catch(() => {})
    api.getDccAutostart('zbrush').then(r => {
      setAutostartInstalled(prev => ({ ...prev, zbrush: r.installed }))
      if (r.installed) {
        api.pingDcc('zbrush').then(p => setZbrushServerOk(p.connected)).catch(() => setZbrushServerOk(false))
      }
    }).catch(() => {})
    api.getDccAutostart('maya').then(r => {
      setAutostartInstalled(prev => ({ ...prev, maya: r.installed }))
      if (r.installed) {
        api.pingDcc('maya').then(p => setMayaServerOk(p.connected)).catch(() => setMayaServerOk(false))
      }
    }).catch(() => {})
    api.getDccAutostart('nuke').then(r => {
      setAutostartInstalled(prev => ({ ...prev, nuke: r.installed }))
      if (r.installed) {
        api.pingDcc('nuke').then(p => setNukeServerOk(p.connected)).catch(() => setNukeServerOk(false))
      }
    }).catch(() => {})
    api.getDccAutostart('substance_painter').then(r => {
      setAutostartInstalled(prev => ({ ...prev, substance_painter: r.installed }))
      if (r.installed) {
        api.pingDcc('substance_painter').then(p => setPainterServerOk(p.connected)).catch(() => setPainterServerOk(false))
      }
    }).catch(() => {})
    api.getDccAutostart('mari').then(r => {
      setAutostartInstalled(prev => ({ ...prev, mari: r.installed }))
      if (r.installed) {
        api.pingDcc('mari').then(p => setMariServerOk(p.connected)).catch(() => setMariServerOk(false))
      }
    }).catch(() => {})
    api.getDccAutostart('substance_designer').then(r => {
      setAutostartInstalled(prev => ({ ...prev, substance_designer: r.installed }))
      if (r.installed) {
        api.pingDcc('substance_designer').then(p => setDesignerServerOk(p.connected)).catch(() => setDesignerServerOk(false))
      }
    }).catch(() => {})
    api.getDccAutostart('marvelous').then(r => {
      setAutostartInstalled(prev => ({ ...prev, marvelous: r.installed }))
      if (r.installed) {
        api.pingDcc('marvelous').then(p => setMarvelousServerOk(p.connected)).catch(() => setMarvelousServerOk(false))
      }
    }).catch(() => {})
    api.getDccAutostart('unreal').then(r => {
      setAutostartInstalled(prev => ({ ...prev, unreal: r.installed }))
      if (r.installed) {
        api.pingDcc('unreal').then(p => setUnrealServerOk(p.connected)).catch(() => setUnrealServerOk(false))
      }
    }).catch(() => {})
  }, [])

  // "Installer tous les bridges" (Settings) changed the bridges: refresh the plug icons.
  useEffect(() => {
    const onBridges = () => {
      for (const key of ['houdini', 'zbrush', 'maya', 'nuke', 'substance_painter', 'mari', 'substance_designer', 'marvelous', 'unreal']) {
        api.getDccAutostart(key)
          .then(r => setAutostartInstalled(prev => ({ ...prev, [key]: r.installed })))
          .catch(() => {})
      }
    }
    window.addEventListener('flux:bridges-changed', onBridges)
    return () => window.removeEventListener('flux:bridges-changed', onBridges)
  }, [])

  // Poll Houdini server every 5 s when autostart is installed
  useEffect(() => {
    if (!autostartInstalled.houdini) { setHoudiniServerOk(null); return }
    const poll = () =>
      api.pingDcc('houdini').then(p => setHoudiniServerOk(p.connected)).catch(() => setHoudiniServerOk(false))
    const id = setInterval(poll, 5000)
    return () => clearInterval(id)
  }, [autostartInstalled.houdini])

  // Poll Maya commandPort every 5 s when autostart is installed
  useEffect(() => {
    if (!autostartInstalled.maya) { setMayaServerOk(null); return }
    const poll = () =>
      api.pingDcc('maya').then(p => setMayaServerOk(p.connected)).catch(() => setMayaServerOk(false))
    const id = setInterval(poll, 5000)
    return () => clearInterval(id)
  }, [autostartInstalled.maya])

  // Poll Nuke bridge every 5 s when autostart is installed
  useEffect(() => {
    if (!autostartInstalled.nuke) { setNukeServerOk(null); return }
    const poll = () =>
      api.pingDcc('nuke').then(p => setNukeServerOk(p.connected)).catch(() => setNukeServerOk(false))
    const id = setInterval(poll, 5000)
    return () => clearInterval(id)
  }, [autostartInstalled.nuke])

  // Poll Painter bridge every 5 s when the plugin is installed
  useEffect(() => {
    if (!autostartInstalled.substance_painter) { setPainterServerOk(null); return }
    const poll = () =>
      api.pingDcc('substance_painter').then(p => setPainterServerOk(p.connected)).catch(() => setPainterServerOk(false))
    const id = setInterval(poll, 5000)
    return () => clearInterval(id)
  }, [autostartInstalled.substance_painter])

  // Poll Mari bridge every 5 s when the plugin is installed
  useEffect(() => {
    if (!autostartInstalled.mari) { setMariServerOk(null); return }
    const poll = () =>
      api.pingDcc('mari').then(p => setMariServerOk(p.connected)).catch(() => setMariServerOk(false))
    const id = setInterval(poll, 5000)
    return () => clearInterval(id)
  }, [autostartInstalled.mari])

  // Poll Designer bridge every 5 s when the plugin is installed
  useEffect(() => {
    if (!autostartInstalled.substance_designer) { setDesignerServerOk(null); return }
    const poll = () =>
      api.pingDcc('substance_designer').then(p => setDesignerServerOk(p.connected)).catch(() => setDesignerServerOk(false))
    const id = setInterval(poll, 5000)
    return () => clearInterval(id)
  }, [autostartInstalled.substance_designer])

  // Poll Marvelous bridge every 5 s when the script is written
  useEffect(() => {
    if (!autostartInstalled.marvelous) { setMarvelousServerOk(null); return }
    const poll = () =>
      api.pingDcc('marvelous').then(p => setMarvelousServerOk(p.connected)).catch(() => setMarvelousServerOk(false))
    const id = setInterval(poll, 5000)
    return () => clearInterval(id)
  }, [autostartInstalled.marvelous])

  // Poll the Unreal bridge every 5 s when the host project plugin is installed
  useEffect(() => {
    if (!autostartInstalled.unreal) { setUnrealServerOk(null); return }
    const poll = () =>
      api.pingDcc('unreal').then(p => setUnrealServerOk(p.connected)).catch(() => setUnrealServerOk(false))
    const id = setInterval(poll, 5000)
    return () => clearInterval(id)
  }, [autostartInstalled.unreal])

  // Poll Photoshop COM state every 5 s (no plugin; state = lib/running/ok).
  useEffect(() => {
    const poll = () =>
      api.photoshopStatus().then(s => setPsReason(s.reason)).catch(() => setPsReason(null))
    poll()
    const id = setInterval(poll, 5000)
    return () => clearInterval(id)
  }, [])

  // Photoshop control click: install the lib when missing, else refresh state.
  const handlePhotoshop = useCallback(async () => {
    if (psBusy) return
    setPsBusy(true)
    try {
      if (psReason === 'lib_missing') {
        const r = await api.photoshopInstall()
        if (r.ok) toast.success(trNow('photoshop-python-api installé', 'photoshop-python-api installed'))
        else toast.error(r.message)
      }
      const s = await api.photoshopStatus()
      setPsReason(s.reason)
      if (s.reason === 'ok') toast.success(`${trNow('Photoshop connecté', 'Photoshop connected')}${s.version ? ` (${s.version})` : ''}`)
      else if (s.reason === 'not_running') toast(trNow('Ouvre Photoshop pour connecter', 'Open Photoshop to connect'))
    } catch (e) {
      toast.error(e instanceof Error ? e.message : trNow('Vérification Photoshop échouée', 'Photoshop check failed'))
    } finally {
      setPsBusy(false)
    }
  }, [psBusy, psReason])

  // Poll ZBrush bridge when plugin is installed, every 1.5s: the bridge answers pings
  // without touching ZBrush, and an Export FLUX click must open the Publisher quickly.
  const [zbrushPublishing, setZbrushPublishing] = useState(false)
  useEffect(() => {
    if (!autostartInstalled.zbrush) { setZbrushServerOk(null); setZbrushPublishing(false); return }
    let cancelled = false
    let timer: ReturnType<typeof setTimeout>
    const poll = () => {
      api.pingDcc('zbrush')
        .then(p  => { if (!cancelled) { setZbrushServerOk(p.connected); setZbrushPublishing(!!p.publishing) } })
        .catch(() => { if (!cancelled) { setZbrushServerOk(false); setZbrushPublishing(false) } })
        .finally(() => { if (!cancelled) timer = setTimeout(poll, 1500) })
    }
    poll()
    return () => { cancelled = true; clearTimeout(timer) }
  }, [autostartInstalled.zbrush])

  // Toast transition refs — undefined = initial render sentinel (no toast on first load)
  const prevHoudiniOkToast = useRef<boolean | null | undefined>(undefined)
  const prevZbrushOkToast  = useRef<boolean | null | undefined>(undefined)
  const prevMayaOkToast    = useRef<boolean | null | undefined>(undefined)

  // Auto-navigate to the Publisher (ZBrush selected) when Export FLUX is clicked in
  // ZBrush: the bridge answers "publishing" while it waits in its freeze loop.
  const prevZbrushPublishing = useRef(false)
  useEffect(() => {
    if (zbrushPublishing && !prevZbrushPublishing.current) {
      navigate('/publisher', { state: { zbrushConnected: true } })
    }
    prevZbrushPublishing.current = zbrushPublishing
  }, [zbrushPublishing, navigate])

  // Server status toasts — only on transitions, skip very first render
  useEffect(() => {
    const prev = prevHoudiniOkToast.current
    prevHoudiniOkToast.current = houdiniServerOk
    if (prev === undefined) return
    if (houdiniServerOk === false && prev !== false)
      toast.warning(trNow("Houdini · serveur non connecté. Rouvrir Houdini pour l'activer.", 'Houdini · server not connected. Reopen Houdini to enable it.'), { duration: 7000 })
    else if (houdiniServerOk === true && prev !== true)
      toast.success(trNow('Houdini · serveur connecté', 'Houdini · server connected'), { duration: 3000 })
  }, [houdiniServerOk]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const prev = prevZbrushOkToast.current
    prevZbrushOkToast.current = zbrushServerOk
    if (prev === undefined) return
    if (zbrushServerOk === false && prev !== false)
      toast.warning(trNow("ZBrush · bridge non connecté. Ouvrir ZBrush pour l'activer.", 'ZBrush · bridge not connected. Open ZBrush to enable it.'), { duration: 7000 })
    else if (zbrushServerOk === true && prev !== true)
      toast.success(trNow('ZBrush · bridge actif', 'ZBrush · bridge active'), { duration: 3000 })
  }, [zbrushServerOk]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const prev = prevMayaOkToast.current
    prevMayaOkToast.current = mayaServerOk
    if (prev === undefined) return
    if (mayaServerOk === false && prev !== false)
      toast.warning(trNow("Maya · commandPort non connecté. Rouvrir Maya pour l'activer.", 'Maya · commandPort not connected. Reopen Maya to enable it.'), { duration: 7000 })
    else if (mayaServerOk === true && prev !== true)
      toast.success(trNow('Maya · commandPort connecté', 'Maya · commandPort connected'), { duration: 3000 })
  }, [mayaServerOk]) // eslint-disable-line react-hooks/exhaustive-deps

  // "Installer tous les bridges" (2026-10-09), same endpoint as the Settings button.
  const [installingAll, setInstallingAll] = useState(false)
  const handleInstallAllBridges = async () => {
    setInstallingAll(true)
    try {
      const { results } = await api.installAllBridges()
      const count = (s: string) => results.filter(r => r.status === s).length
      const summary = t('settings.bridges.summary', { ok: count('ok'), skip: count('skip'), error: count('error') })
      if (count('error')) toast.error(summary)
      else toast.success(summary)
      window.dispatchEvent(new CustomEvent('flux:bridges-changed'))
    } catch (e) {
      toast.error(e instanceof Error ? e.message : String(e))
    } finally {
      setInstallingAll(false)
    }
  }

  const handleAutoFindAll = async () => {
    setFindingAll(true)
    await Promise.allSettled(
      SOFTWARE.map(async s => {
        try {
          const res = await api.findDccExe(s.key)
          if (res.found && res.path) {
            setDccPaths(prev => ({ ...prev, [s.key]: res.path! }))
            setFindResult(prev => ({ ...prev, [s.key]: true }))
          } else {
            setFindResult(prev => ({ ...prev, [s.key]: false }))
          }
        } catch {
          setFindResult(prev => ({ ...prev, [s.key]: false }))
        }
      })
    )
    setFindingAll(false)
    setTimeout(() => setFindResult({}), 3000)
  }

  const _setServerOk = (key: string, value: boolean | null) => {
    if (key === 'houdini') setHoudiniServerOk(value)
    if (key === 'zbrush')  setZbrushServerOk(value)
    if (key === 'maya')    setMayaServerOk(value)
    if (key === 'nuke')    setNukeServerOk(value)
    if (key === 'substance_painter') setPainterServerOk(value)
    if (key === 'mari')    setMariServerOk(value)
    if (key === 'substance_designer') setDesignerServerOk(value)
    if (key === 'marvelous') setMarvelousServerOk(value)
    if (key === 'unreal')  setUnrealServerOk(value)
  }

  const PLUG_KEYS = ['houdini', 'zbrush', 'maya', 'nuke', 'substance_painter', 'mari', 'substance_designer', 'marvelous', 'unreal']

  const handleToggleAutostart = async (key: string) => {
    if (!PLUG_KEYS.includes(key)) return
    setAutostartLoading(prev => new Set(prev).add(key))
    try {
      if (autostartInstalled[key]) {
        await api.removeDccAutostart(key)
        setAutostartInstalled(prev => ({ ...prev, [key]: false }))
        _setServerOk(key, null)
      } else {
        await api.installDccAutostart(key)
        setAutostartInstalled(prev => ({ ...prev, [key]: true }))
        if (key === 'houdini') {
          toast.success(trNow('Plug Houdini installé', 'Houdini plug installed'), {
            description: trNow('Relance Houdini quand tu le souhaites pour charger le plug et les modifications. Ta session reste ouverte.', 'Restart Houdini when you like to load the plug and the changes. Your session stays open.'),
            duration: 10000,
          })
        }
        // Ping to confirm the bridge already runs (the software may already be open).
        const name = SOFTWARE.find(x => x.key === key)?.name ?? key
        try {
          const pong = await api.pingDcc(key)
          _setServerOk(key, pong.connected)
          if (key !== 'houdini') toast.success(`${name} · ${pong.connected ? trNow('bridge connecté', 'bridge connected') : trNow('bridge installé', 'bridge installed')}`, { duration: 3000 })
        } catch {
          _setServerOk(key, false)
          if (key !== 'houdini') toast.success(`${name} · ${trNow('bridge installé', 'bridge installed')}`, { duration: 3000 })
        }
      }
    } catch (e) {
      toast.error(`Autostart · ${e instanceof Error ? e.message : String(e)}`, { duration: 8000 })
    } finally {
      setAutostartLoading(prev => { const n = new Set(prev); n.delete(key); return n })
    }
  }

  // Marvelous 2024 cannot start a script by itself: the artist pastes this line in
  // Script > Python once per session. No " and no \ : its editor mangles them.
  const handleCopyMarvelousLine = async () => {
    try {
      const { startup_file } = await api.getDccAutostart('marvelous')
      if (!startup_file) throw new Error(trNow('script absent, installe le bridge', 'script missing, install the bridge'))
      await navigator.clipboard.writeText(`exec(open('${startup_file.replace(/\\/g, '/')}').read())`)
      toast.success(trNow('Ligne copiée', 'Line copied'), { description: trNow('Dans Marvelous : Script > Python, colle la ligne puis Run.', 'In Marvelous: Script > Python, paste the line then Run.'), duration: 6000 })
    } catch (e) {
      toast.error(`${trNow('Copie impossible', 'Could not copy')} · ${e instanceof Error ? e.message : String(e)}`, { duration: 6000 })
    }
  }

  const handlePickPath = async (key: string) => {
    const path = await window.electronAPI?.openFile([{ name: 'Executable', extensions: ['exe', 'app', ''] }])
    if (!path) return
    await api.updateSettings({ dcc_path: { [key]: path } })
    setDccPaths(prev => ({ ...prev, [key]: path }))
  }

  // Before launching Maya, check for a stuck ("zombie") Maya still holding the
  // commandPort (port 7001). A close-before-ready or force-killed session can leave
  // a headless maya.exe holding the port so every new Maya fails to bind it. When
  // detected we don't launch silently — we ask first (a toast with a "close it &
  // launch" action), then reap and proceed. For non-Maya, or a free port, launch now.
  const guardMayaPort = async (key: string, proceed: () => Promise<void>): Promise<void> => {
    if (key !== 'maya') { await proceed(); return }
    let stuck = false
    try { stuck = (await api.getMayaPortStatus()).stuck } catch { stuck = false }
    if (!stuck) { await proceed(); return }
    toast.warning(trNow('Une instance Maya bloquée occupe le port 7001', 'A stuck Maya instance holds port 7001'), {
      description: trNow('Ferme-la pour pouvoir lancer une nouvelle session Maya connectée à FLUX.', 'Close it to start a new Maya session connected to FLUX.'),
      duration: 12000,
      action: {
        label: trNow('La fermer et lancer', 'Close it and launch'),
        onClick: () => { void (async () => {
          try {
            const r = await api.reapMayaPort()
            if (r.killed) { toast.success(trNow('Instance Maya bloquée fermée', 'Stuck Maya instance closed')); await proceed() }
            else toast.error(trNow('Impossible de fermer l’instance bloquée', 'Could not close the stuck instance'), { duration: 6000 })
          } catch { toast.error(trNow('Impossible de fermer l’instance bloquée', 'Could not close the stuck instance'), { duration: 6000 }) }
        })() },
      },
    })
  }

  // Reap a stuck Maya from the persistent row indicator (independent of any launch).
  // The status monitor surfaces `stuck` continuously, so this can be triggered even
  // when Maya was launched outside FLUX or the user never relaunches from here.
  const handleReapMaya = async (): Promise<void> => {
    if (reapingMaya) return
    setReapingMaya(true)
    try {
      const r = await api.reapMayaPort()
      if (r.killed) toast.success(trNow('Instance Maya bloquée fermée', 'Stuck Maya instance closed'))
      else toast.error(trNow('Impossible de fermer l’instance bloquée', 'Could not close the stuck instance'), { duration: 6000 })
    } catch {
      toast.error(trNow('Impossible de fermer l’instance bloquée', 'Could not close the stuck instance'), { duration: 6000 })
    } finally {
      setReapingMaya(false)
    }
  }

  // Says how a launch went. The project's version missing here: nothing started, launching another one is the artist's choice.
  const reportLaunch = (name: string, res: LaunchResult, launchVersion: (version: string) => Promise<void>, detail = '') => {
    if (res.launched) { toast.success(`${name} ${trNow('lancé', 'launched')}${detail}`, { duration: 4000 }); return }
    if (!res.missing_version) { toast.error(`${name} · ${trNow('introuvable', 'not found')}`, { duration: 6000 }); return }
    const installed = res.installed ?? []
    const other = installed[0]
    toast.error(trNow(`${name} ${res.missing_version} n’est pas installé sur ce PC`, `${name} ${res.missing_version} is not installed on this PC`), {
      description: `${trNow('C’est la version du projet. Installées ici :', 'It is the project’s version. Installed here:')} ${installed.join(', ') || trNow('aucune', 'none')}`,
      duration: 15000,
      action: other ? { label: trNow(`Lancer ${other} cette fois`, `Launch ${other} this time`), onClick: () => void launchVersion(other) } : undefined,
    })
  }

  const handleLaunch = async (key: string, version?: string) => {
    setLaunching(prev => new Set(prev).add(key))
    const name = SOFTWARE.find(s => s.key === key)?.name ?? key
    try {
      await guardMayaPort(key, async () => {
        reportLaunch(name, await api.launchDcc(key, version), other => handleLaunch(key, other))
      })
    } catch {
      toast.error(`${name} · ${trNow('erreur de lancement', 'launch error')}`, { duration: 6000 })
    } finally {
      setLaunching(prev => { const next = new Set(prev); next.delete(key); return next })
    }
  }

  // Unreal (ADR 0052): the FLUX stage actor shows a shot stage; reload re-reads changed layers.
  const handleUnrealOpenStage = async () => {
    const path = await window.electronAPI?.openFile([{ name: 'USD', extensions: ['usd', 'usda', 'usdc'] }])
    if (!path) return
    setUnrealBusy(true)
    const pending = toast.loading(trNow('Unreal charge le stage…', 'Unreal is loading the stage…'))
    try {
      const r = await api.unrealOpenStage(path)
      toast.success(`${trNow('Stage ouvert dans Unreal', 'Stage opened in Unreal')} (${r.seconds} s)`, { duration: 4000 })
    } catch (e) {
      toast.error(`Unreal · ${e instanceof Error ? e.message : String(e)}`, { duration: 8000 })
    } finally {
      toast.dismiss(pending)
      setUnrealBusy(false)
    }
  }

  const handleUnrealReload = async () => {
    setUnrealBusy(true)
    try {
      const r = await api.unrealReload()
      const count = r.changed?.length ?? 0
      toast.success(r.mode === 'full' ? `${trNow('Stage rechargé en entier', 'Whole stage reloaded')} (${r.seconds} s)`
        : count ? `${count} ${trNow('layer(s) rechargé(s)', 'layer(s) reloaded')} (${r.seconds} s)` : trNow('Rien n’a changé sur le disque', 'Nothing changed on disk'), { duration: 4000 })
    } catch (e) {
      toast.error(`Unreal · ${e instanceof Error ? e.message : String(e)}`, { duration: 8000 })
    } finally {
      setUnrealBusy(false)
    }
  }

  // Launch the chosen preset (or the empty default scene) in *soft*.
  const runNewScene = async (soft: string, preset: Preset | null, version?: string) => {
    const name = SOFTWARE.find(s => s.key === soft)?.name ?? soft
    // A FLUX render preset whose scene is not on disk yet is built first (about a minute).
    const building = preset?.builtin && !preset.exists
      ? toast.loading(`${trNow('Création de la scène', 'Building the scene')} ${preset.name}…`) : undefined
    try {
      await guardMayaPort(soft, async () => {
        const res = preset
          ? await api.launchPreset(activeProject, preset.id, soft, version)
          : await api.launchDcc(soft, version)
        reportLaunch(name, res, other => runNewScene(soft, preset, other), preset ? ` · ${preset.name}` : '')
      })
    } catch (e) {
      toast.error(`${name} · ${e instanceof Error ? e.message : trNow('erreur de lancement', 'launch error')}`, { duration: 6000 })
    } finally {
      if (building !== undefined) toast.dismiss(building)
      if (preset?.builtin) window.dispatchEvent(new Event('flux:refresh'))
    }
  }

  // Everything a software offers, in one click menu (ADR 0044).
  const renderLauncherMenu = (soft: string) => {
    const name = SOFTWARE.find(x => x.key === soft)?.name ?? soft
    const statusKey = DCC_STATUS_KEYS[soft] ?? soft
    const connected = dccDot(dccStatus, soft) === 'ok'
    const installed = !!autostartInstalled[soft]
    const plugOk = installed && (soft === 'houdini' ? houdiniServerOk : soft === 'zbrush' ? zbrushServerOk : soft === 'maya' ? mayaServerOk
      : soft === 'nuke' ? nukeServerOk : soft === 'substance_painter' ? painterServerOk : soft === 'mari' ? mariServerOk
      : soft === 'substance_designer' ? designerServerOk : soft === 'marvelous' ? marvelousServerOk
      : soft === 'unreal' ? unrealServerOk : null) === true
    const instances = dccStatus[statusKey]?.instances ?? []
    const mayaStuck = soft === 'maya' && !!dccStatus[statusKey]?.stuck
    const canDisconnect = soft === 'maya' || soft === 'houdini'
    // New Scene: presets of the active project for this soft, grouped by TASK token.
    const linked = presets.filter(p => p.soft === soft && p.file)
    const groups = new Map<string, Preset[]>()
    for (const p of linked) {
      const key = p.task || 'default'
      groups.set(key, [...(groups.get(key) ?? []), p])
    }
    const tasks = [...groups.keys()].filter(k => k !== 'default').sort()
    const presetItem = (p: Preset) => (
      <Menu.Item key={p.id} className="launcher-menu-item" title={p.file ?? ''} onSelect={() => void runNewScene(soft, p)}>
        <FilePlus2 size={13} />{p.name}
      </Menu.Item>
    )
    return <>
      <Menu.Label className="launcher-menu-label">{name}</Menu.Label>
      <Menu.Item className="launcher-menu-item launcher-menu-primary" disabled={launching.has(soft)} onSelect={() => void handleLaunch(soft)}>
        <Play size={13} fill="currentColor" />{connected ? tr('Nouvelle instance', 'New instance') : tr('Lancer', 'Launch')}
      </Menu.Item>
      {soft === 'unreal' && <>
        <Menu.Item className="launcher-menu-item" disabled={!connected || unrealBusy} onSelect={() => void handleUnrealOpenStage()}>
          <FolderOpen size={13} />{tr('Ouvrir un stage USD…', 'Open a USD stage…')}<span className="launcher-menu-hint">{connected ? '' : tr('Unreal fermé', 'Unreal closed')}</span>
        </Menu.Item>
        <Menu.Item className="launcher-menu-item" disabled={!connected || unrealBusy} onSelect={() => void handleUnrealReload()}>
          <RefreshCw size={13} />{tr('Recharger le stage', 'Reload the stage')}
        </Menu.Item>
      </>}
      {soft !== 'unreal' && <Menu.Sub>
        <Menu.SubTrigger className="launcher-menu-item" disabled={!activeProject}>
          <FilePlus2 size={13} />{tr('Nouvelle scène', 'New scene')}<span className="launcher-menu-hint">{activeProject ? '' : tr('aucun projet', 'no project')}</span><ChevronRight size={12} />
        </Menu.SubTrigger>
        <Menu.Portal>
          <Menu.SubContent className="launcher-menu" sideOffset={4} collisionPadding={10}>
            <Menu.Item className="launcher-menu-item" onSelect={() => void runNewScene(soft, null)}><Play size={13} />{tr('Scène vide', 'Empty scene')}</Menu.Item>
            {(groups.get('default') ?? []).map(presetItem)}
            {tasks.map(task => (
              <Menu.Sub key={task}>
                <Menu.SubTrigger className="launcher-menu-item"><span className="launcher-menu-token">{task}</span><span style={{ flex: 1 }} /><ChevronRight size={12} /></Menu.SubTrigger>
                <Menu.Portal>
                  <Menu.SubContent className="launcher-menu" sideOffset={4} collisionPadding={10}>
                    {(groups.get(task) ?? []).map(presetItem)}
                  </Menu.SubContent>
                </Menu.Portal>
              </Menu.Sub>
            ))}
          </Menu.SubContent>
        </Menu.Portal>
      </Menu.Sub>}
      {/* The instance FLUX works with is chosen here (2026-11-06). Maya and Houdini can
          be disconnected: their publish then waits for a choice. */}
      {instances.length > 0 && (instances.length > 1 || canDisconnect) && <>
        <Menu.Separator className="launcher-menu-separator" />
        <Menu.Label className="launcher-menu-label">{instances.length > 1 ? tr('Choisir l’instance', 'Choose the instance') : 'Instance'}</Menu.Label>
        {instances.map(inst => {
          const active = inst.port === activePort(statusKey)
          return (
            <Menu.Item key={inst.id} className="launcher-menu-item" onSelect={() => setActivePort(statusKey, inst.port)}
              title={[inst.scene, inst.pid ? `pid ${inst.pid}` : ''].filter(Boolean).join(' · ')}>
              <span style={{ width: 13, display: 'inline-flex', flexShrink: 0 }}>{active && <Check size={13} color="var(--accent-hi)" />}</span>
              <span style={{ flex: 1, minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                {inst.scene != null ? inst.label : inst.pid ? `pid ${inst.pid}` : inst.label}
              </span>
              <span className="launcher-menu-hint">{inst.state === 'busy' ? tr('occupé · ', 'busy · ') : ''}:{inst.port}</span>
              <span role="button" title={`${tr('Fermer', 'Close')} ${name} :${inst.port}`}
                onClick={e => { e.stopPropagation(); setLauncherMenu(null); void closeInstance(statusKey, name, inst.port) }}
                style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', width: 16, height: 16, borderRadius: 4, color: 'var(--ink-4)', flexShrink: 0 }}
                onMouseEnter={e => { e.currentTarget.style.color = 'var(--err)' }}
                onMouseLeave={e => { e.currentTarget.style.color = 'var(--ink-4)' }}>
                <X size={10} strokeWidth={2.25} />
              </span>
            </Menu.Item>
          )
        })}
        {canDisconnect && activePort(statusKey) != null && (
          <Menu.Item className="launcher-menu-item" title={tr(`FLUX n'utilise plus ${name}, qui reste ouvert`, `FLUX stops using ${name}, which stays open`)} onSelect={() => disconnect(statusKey)}>
            <Unplug size={13} />{tr('Déconnecter', 'Disconnect')}
          </Menu.Item>
        )}
        {canDisconnect && isDisconnected(statusKey) && (
          <Menu.Label className="launcher-menu-label" style={{ fontWeight: 400, textTransform: 'none', letterSpacing: 0 }}>{tr('Déconnecté : choisis une instance', 'Disconnected: choose an instance')}</Menu.Label>
        )}
      </>}
      {mayaStuck && (
        <Menu.Item className="launcher-menu-item launcher-menu-danger" disabled={reapingMaya} onSelect={() => void handleReapMaya()}>
          <AlertTriangle size={13} />{tr("Fermer l'instance bloquée (port 7001)", 'Close the stuck instance (port 7001)')}
        </Menu.Item>
      )}
      <Menu.Separator className="launcher-menu-separator" />
      <Menu.Item className="launcher-menu-item" onSelect={() => void handlePickPath(soft)} title={dccPaths[soft] ?? ''}>
        <FolderOpen size={13} />{dccPaths[soft] ? tr('Changer le chemin…', 'Change the path…') : tr('Définir le chemin…', 'Set the path…')}
        {!dccPaths[soft] && <span className="launcher-menu-hint warn">{tr('manquant', 'missing')}</span>}
      </Menu.Item>
      {soft !== 'photoshop'
        ? <Menu.Item className="launcher-menu-item" disabled={autostartLoading.has(soft)} onSelect={() => void handleToggleAutostart(soft)}>
            <Plug size={13} />{installed ? tr('Désinstaller le bridge', 'Uninstall the bridge') : tr('Installer le bridge', 'Install the bridge')}
            <span className="launcher-menu-hint">{installed ? (plugOk ? tr('connecté', 'connected') : tr('en attente', 'waiting')) : ''}</span>
          </Menu.Item>
        : <Menu.Item className="launcher-menu-item" disabled={psBusy} onSelect={() => void handlePhotoshop()}>
            {psReason === 'lib_missing' ? <ArrowDownToLine size={13} /> : <Plug size={13} />}
            {psReason === 'lib_missing' ? tr('Installer photoshop-python-api', 'Install photoshop-python-api') : tr('Vérifier Photoshop', 'Check Photoshop')}
            <span className="launcher-menu-hint">{psReason === 'ok' ? tr('connecté', 'connected') : psReason === 'not_running' ? tr('fermé', 'closed') : ''}</span>
          </Menu.Item>}
      {soft === 'marvelous' && installed && (
        <Menu.Item className="launcher-menu-item" onSelect={() => void handleCopyMarvelousLine()}>
          <ClipboardList size={13} />{tr('Copier la ligne Script > Python', 'Copy the Script > Python line')}
          <span className="launcher-menu-hint">{plugOk ? '' : tr('à coller', 'to paste')}</span>
        </Menu.Item>
      )}
      <Menu.Item className="launcher-menu-item" disabled={findingAll} onSelect={() => void handleAutoFindAll()}>
        <Search size={13} />{tr('Auto-détecter les chemins', 'Find the paths automatically')}
      </Menu.Item>
      <Menu.Item className="launcher-menu-item" disabled={installingAll} onSelect={() => void handleInstallAllBridges()}>
        <Plug size={13} />{installingAll ? tr('Installation des bridges…', 'Installing the bridges…') : t('settings.bridges.all')}
      </Menu.Item>
      <Menu.Separator className="launcher-menu-separator" />
      <Menu.Item className="launcher-menu-item" onSelect={openWorkProfile}><UserRound size={13} />{tr('Profil de travail…', 'Work profile…')}</Menu.Item>
    </>
  }

  // ADR 0044: the official mark (accent) + one wide Play button. A click on Play opens
  // every action of the software (launch, new scene, instances, path, bridge); nothing
  // happens on hover. Only states to act on stay visible (flag on the button).
  const launcherRows = <>
    {SOFTWARE.filter(s => isDccEnabled(s.key)).map(s => {
      const statusKey      = DCC_STATUS_KEYS[s.key] ?? s.key
      const connected      = dccDot(dccStatus, s.key) === 'ok'
      const isLoading      = launching.has(s.key)
      const hasPath        = !!dccPaths[s.key]
      const findOk         = findResult[s.key]
      const mayaStuck      = s.key === 'maya' && !!dccStatus[statusKey]?.stuck
      const instances      = dccStatus[statusKey]?.instances ?? []
      const statusBusy     = !!dccStatus[statusKey]?.busy
      const statusNoBridge = !!dccStatus[statusKey]?.no_bridge
      const state = mayaStuck ? 'err' : statusBusy || (statusNoBridge && !connected) ? 'warn' : connected ? 'ok' : ''
      const stateText = mayaStuck ? tr('Instance bloquée sur le port 7001', 'Instance stuck on port 7001')
        : statusBusy ? tr('Occupé (un export tourne)', 'Busy (an export is running)')
        : statusNoBridge && !connected ? tr('Ouvert sans le bridge FLUX', 'Open without the FLUX bridge')
        : connected ? `${tr('Connecté', 'Connected')}${instances.length === 1 && instances[0].scene != null ? ` · ${instances[0].label}` : ''}`
        : tr('Fermé', 'Closed')
      const flag = mayaStuck ? 'err' : (!hasPath || findOk === false) ? 'warn' : ''
      const open = launcherMenu?.soft === s.key
      return (
        <div key={s.key} className="dcc-row"
          onContextMenu={e => { e.preventDefault(); setLauncherMenu({ soft: s.key, x: e.clientX, y: e.clientY }) }}>
          <span className="dcc-logo-slot" title={`${s.name} · ${stateText}`} style={{ opacity: connected ? 1 : 0.62 }}>
            <DccLogo dcc={s.key} size={18} title={s.name} />
            {state && <span className={`dcc-state ${state}`} />}
          </span>
          {/* Launch = starts the software at once; the gear opens every other action. */}
          <button type="button" className={`dcc-play${connected ? ' live' : ''}`} disabled={isLoading}
            aria-label={`${tr('Lancer', 'Launch')} ${s.name}`} title={`${connected ? tr('Nouvelle instance', 'New instance') : tr('Lancer', 'Launch')} · ${stateText}`}
            onClick={() => void handleLaunch(s.key)}>
            {isLoading
              ? <Loader size={11} strokeWidth={2} style={{ animation: 'spin 1s linear infinite' }} />
              : <Play size={11} strokeWidth={2} fill="currentColor" />}
            {instances.length > 1 && <span className="dcc-count">×{instances.length}</span>}
          </button>
          <Menu.Root open={open} onOpenChange={o => setLauncherMenu(o ? { soft: s.key, x: 0, y: 0 } : null)} modal={false}>
            <Menu.Trigger asChild>
              <button type="button" className="dcc-gear" aria-label={tr(`${s.name} : actions`, `${s.name}: actions`)} title={tr("Plus d'actions", 'More actions')}>
                <Settings size={13} strokeWidth={1.8} />
                {flag && <span className={`dcc-flag ${flag}`} />}
              </button>
            </Menu.Trigger>
            <Menu.Portal>
              <Menu.Content className="launcher-menu" side="right" align="start" sideOffset={6} collisionPadding={10}>
                {renderLauncherMenu(s.key)}
              </Menu.Content>
            </Menu.Portal>
          </Menu.Root>
        </div>
      )
    })}
    {/* Tractor farm render (ADR 0015): not a DCC (not in SOFTWARE), but the row looks like one.
        Play opens Tractor in its own window (single instance); the gear opens it in this window. */}
    <div className="dcc-row">
      <span className="dcc-logo-slot" title="Tractor" style={{ opacity: pathname === '/render' ? 1 : 0.62 }}>
        <DccLogo dcc="tractor" size={18} title="Tractor" />
      </span>
      <button type="button" className="dcc-play" aria-label={tr('Lancer Tractor', 'Launch Tractor')} title={tr('Ouvrir Tractor dans sa fenêtre', 'Open Tractor in its own window')}
        onClick={() => { if (window.electronAPI?.detachPage) window.electronAPI.detachPage('/render'); else navigate('/render') }}>
        <Play size={11} strokeWidth={2} fill="currentColor" />
      </button>
      <Menu.Root modal={false}>
        <Menu.Trigger asChild>
          <button type="button" className="dcc-gear" aria-label={tr('Tractor : actions', 'Tractor: actions')} title={tr("Plus d'actions", 'More actions')}>
            <Settings size={13} strokeWidth={1.8} />
          </button>
        </Menu.Trigger>
        <Menu.Portal>
          <Menu.Content className="launcher-menu" side="right" align="start" sideOffset={6} collisionPadding={10}>
            <Menu.Item className="launcher-menu-item" onSelect={() => navigate('/render')}><ServerCog size={13} />{tr('Ouvrir dans FLUX', 'Open in FLUX')}</Menu.Item>
          </Menu.Content>
        </Menu.Portal>
      </Menu.Root>
    </div>
  </>

  if (railEnabled) {
    const item = (id: string, icon: React.ElementType, label: string, group: string, route: string, extra?: Partial<RailItem>): RailItem => ({
      id, icon, label, group, route, active: pathname === route, onClick: () => navigate(route), ...extra,
    })
    const onProduction = pathname === '/production'
    const sections: RailItem[][] = [
      [item('home', Home, t('nav.home'), '', '/', { notif: unreadMentions })],
      [
        item('production', ClipboardList, t('nav.production'), 'Production', '/production', { active: onProduction }),
        // Assets / Shots only exist in the wide bar otherwise: shown here while on Production.
        ...(onProduction ? (['asset', 'shot'] as const).map((mode): RailItem => ({
          id: `production-${mode}`, icon: mode === 'asset' ? Box : Clapperboard, label: t(mode === 'asset' ? 'prod.mode.asset' : 'prod.mode.shot'),
          group: 'Production', child: true, active: productionMode === mode, onClick: () => navigate(`/production?mode=${mode}`),
        })) : []),
      ],
      [
        item('calendar', CalendarDays, t('nav.calendar'), 'Team', '/calendar'),
        ...(toolVisible ? [item('tool', Wrench, t('nav.tool'), 'Team', '/tool', { active: pathname === '/tool' || pathname.startsWith('/tool/') })] : []),
      ],
      [
        item('folders', FolderOpen, t('nav.folderManager'), tr('Fichiers', 'Files'), '/projects'),
        item('publisher', Upload, t('nav.publisher'), tr('Fichiers', 'Files'), '/publisher'),
        item('usd', Layers, t('nav.usd'), tr('Fichiers', 'Files'), '/usd'),
        item('shelf', BookOpen, t('nav.shelfManager'), tr('Fichiers', 'Files'), '/shelf'),
      ],
    ]
    const entries = SOFTWARE.filter(s => isDccEnabled(s.key)).map(s => dccStatus[DCC_STATUS_KEYS[s.key] ?? s.key])
    const launcherState = entries.some(e => e?.stuck) ? 'err' as const
      : entries.some(e => e?.busy) ? 'warn' as const
      : entries.some(e => e?.connected) ? 'ok' as const : '' as const
    return <NavRail sections={sections} launcher={launcherRows} launcherState={launcherState} />
  }

  return (
    <div style={{
      width: 200, borderRight: '1px solid var(--rule)',
      background: 'var(--paper)',
      display: 'flex', flexDirection: 'column',
      flexShrink: 0,
    }}>
      <div style={{ padding: '10px 0 0' }}>
        <NavItem icon={Home} label={t('nav.home')} active={pathname === '/'} notif={unreadMentions} notifRed route="/" onClick={() => navigate('/')} />
      </div>

      {/* Three profiles of the pipe (2026-11-06): Production, Team, Fichiers. */}
      <NavGroup title="PRODUCTION">
        <div className="production-nav-row">
          <NavItem icon={ClipboardList} label={t('nav.production')} active={pathname === '/production'} indent route="/production" onClick={() => { setProductionExpanded(v => !v); if (pathname !== '/production') { openingProduction.current = true; navigate('/production') } }} />
          <button className="production-nav-pin" aria-label={productionPinned ? t('nav.production.unpin') : t('nav.production.pin')} title={productionPinned ? t('nav.production.unpin') : t('nav.production.pin')} aria-pressed={productionPinned} onClick={() => { if (productionPinned && pathname !== '/production') setProductionExpanded(false); toggleProductionPinned() }}><Pin size={13} strokeWidth={1.75} fill={productionPinned ? 'currentColor' : 'none'} style={{ transform: 'rotate(45deg)' }} /></button>
        </div>
        {(productionPinned || productionExpanded) && <div className="production-nav-children" aria-label={t('nav.production.modes')}>{(['asset', 'shot'] as const).map(mode => <button key={mode} className={`nav production-mode${pathname === '/production' && productionMode === mode ? ' active' : ''}`} style={{ paddingLeft: 14, width: '100%', border: 0, textAlign: 'left' }} onClick={() => navigate(`/production?mode=${mode}`)}>{t(mode === 'asset' ? 'prod.mode.asset' : 'prod.mode.shot')}</button>)}</div>}
      </NavGroup>

      <NavGroup title="TEAM">
        <NavItem icon={CalendarDays}   label={t('nav.calendar')}       active={pathname === '/calendar'}  indent route="/calendar" onClick={() => navigate('/calendar')} />
        {/* P7 (04 §6): TOOL shows once a page exists, or for a Team TD who can create the first one.
            The board stays a TOOL widget, no entry of its own (2026-11-06). */}
        {toolVisible && <NavItem icon={Wrench} label={t('nav.tool')} active={pathname === '/tool' || pathname.startsWith('/tool/')} indent route="/tool" onClick={() => navigate('/tool')} />}
      </NavGroup>

      <NavGroup title={tr('FICHIERS', 'FILES')}>
        <NavItem icon={FolderOpen} label={t('nav.folderManager')} active={pathname === '/projects'}  indent route="/projects" onClick={() => navigate('/projects')} />
        <NavItem icon={Upload}    label={t('nav.publisher')}     active={pathname === '/publisher'} indent route="/publisher" onClick={() => navigate('/publisher')} />
        {/* Action engine test bench (Phase 2): route kept at /action-publish, hidden
            from the menu on purpose. It is NOT a replacement for the Publisher. */}
        <NavItem icon={Layers}     label={t('nav.usd')}  active={pathname === '/usd'}       indent route="/usd" onClick={() => navigate('/usd')} />
        <NavItem icon={BookOpen}       label={t('nav.shelfManager')}   active={pathname === '/shelf'}     indent route="/shelf" onClick={() => navigate('/shelf')} />
      </NavGroup>

      <NavGroup title="LAUNCHER">
        {launcherRows}
      </NavGroup>

      <div style={{ flex: 1 }} />

    </div>
  )
}
