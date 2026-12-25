// Render.tsx: Tractor farm render window (ADR 0015).
//
// Five tabs (pages/render/*): "Lancer" (a shot or published USD; farm share, machines and start time
// folded), "Image" (size, engine and AOVs of the USD render), "Jobs" (every Tractor job like the Dashboard, actions on FLUX jobs only), "Farm" (who uses
// the farm: blade states, team cap, per team, per room) and "Avance" (team settings in render.json).
// Backend: routers/render.py, features/render/api.py (brick flux_render). Jobs poll every 15 s, the farm every 30 s (the farm
// poll also runs the team cap balancer), only while this page is mounted.

import { useCallback, useEffect, useState } from 'react'
import { toast } from 'sonner'
import { api } from '../api/client'
import type {
  RenderFarm, RenderJob, RenderJobScope, RenderSettings, RenderSettingsResponse, RenderShareRule, RenderShot,
} from '../api/client'
import { startAdaptivePoll } from '../lib/adaptivePoll'
import { useProject } from '../ProjectContext'
import { AdvancedTab } from './render/AdvancedTab'
import { FarmTab } from './render/FarmTab'
import { ImageTab } from './render/ImageTab'
import { JobsTab } from './render/JobsTab'
import { DenoiseForm } from './render/DenoiseForm'
import { LaunchTab } from './render/LaunchTab'
import { PageTabs } from '../components/shared/ui'
import { Banner, errMsg, hint, openDir, useTr } from './render/renderUi'

const JOBS_POLL_MS = 15_000
const FARM_POLL_MS = 30_000
const TAB_KEY = 'flux.render.tab'

type Tab = 'launch' | 'image' | 'jobs' | 'farm' | 'advanced'
const TABS: Tab[] = ['launch', 'image', 'jobs', 'farm', 'advanced']

function usePoll(name: string, ms: number, load: () => Promise<void>) {
  useEffect(() => {
    void load()
    const stop = startAdaptivePoll(name, ms, load)
    const onRefresh = () => { void load() }
    window.addEventListener('flux:refresh', onRefresh)
    return () => { stop(); window.removeEventListener('flux:refresh', onRefresh) }
  }, [name, ms, load])
}

export function Render() {
  const { project } = useProject()
  const { tr } = useTr()
  const [tab, setTabState] = useState<Tab>(() => {
    try { const t = localStorage.getItem(TAB_KEY) as Tab; return TABS.includes(t) ? t : 'launch' } catch { return 'launch' }
  })
  const setTab = (t: Tab) => { setTabState(t); try { localStorage.setItem(TAB_KEY, t) } catch { /* private window */ } }
  const [settings, setSettings] = useState<RenderSettings | null>(null)
  const [warning, setWarning] = useState<string | null>(null)
  const [shots, setShots] = useState<RenderShot[]>([])
  const [scope, setScope] = useState<RenderJobScope>('all')   // whole farm by default (2026-10-23)
  const [days, setDays] = useState(30)
  const [jobs, setJobs] = useState<RenderJob[]>([])
  const [jobsDry, setJobsDry] = useState(false)
  const [farm, setFarm] = useState<RenderFarm | null>(null)

  const [farmTeams, setFarmTeams] = useState<string[]>([])
  // Kept on the page: both are polled, a message at each poll would pile up.
  const [jobsProblem, setJobsProblem] = useState('')
  const [farmProblem, setFarmProblem] = useState('')
  const [teamWarning, setTeamWarning] = useState<string | null>(null)
  const [farmShares, setFarmShares] = useState<Record<string, RenderShareRule> | null>(null)

  const applySettings = useCallback((r: RenderSettingsResponse) => {
    setSettings(r.settings); setWarning(r.warning)
    setFarmTeams(r.farm_teams ?? []); setTeamWarning(r.team_warning ?? null); setFarmShares(r.farm_shares ?? null)
  }, [])

  useEffect(() => {
    if (!project) return
    let live = true
    setSettings(null)
    api.renderSettings(project).then(r => { if (live) applySettings(r) })
      .catch(e => toast.error(`${tr('Réglages de rendu indisponibles', 'Render settings unavailable')} : ${errMsg(e)}`))
    api.renderShots(project).then(r => { if (live) setShots(r.shots) }).catch(() => { if (live) setShots([]) })
    return () => { live = false }
  }, [project]) // eslint-disable-line react-hooks/exhaustive-deps

  const loadJobs = useCallback(async () => {
    if (!project) return
    try {
      const r = await api.renderJobs(project, scope, days)
      setJobs(r.jobs ?? [])
      setJobsDry(!!r.dry_run)
      setJobsProblem('')
      for (const f of r.finished ?? []) {
        toast.success(`${tr('Rendu terminé', 'Render finished')} : ${f.title}`, {
          action: f.output ? { label: tr('Ouvrir', 'Open'), onClick: () => openDir(f.output!) } : undefined,
        })
      }
    } catch (e) { setJobsProblem(`${tr('Jobs indisponibles', 'Jobs unavailable')} : ${errMsg(e)}`) }
  }, [project, scope, days]) // eslint-disable-line react-hooks/exhaustive-deps

  const loadFarm = useCallback(async () => {
    if (!project) return
    try {
      setFarm(await api.renderFarm(project))
      setFarmProblem('')
    } catch (e) { setFarmProblem(`${tr('Farm indisponible', 'Farm unavailable')} : ${errMsg(e)}`) }
  }, [project]) // eslint-disable-line react-hooks/exhaustive-deps

  usePoll('render-jobs', JOBS_POLL_MS, loadJobs)
  usePoll('render-farm', FARM_POLL_MS, loadFarm)

  if (!project) {
    return <div style={{ padding: 24, fontSize: 12, color: 'var(--ink-3)' }}>{tr('Ouvre un projet pour lancer un rendu.', 'Open a project to launch a render.')}</div>
  }

  const mineRunning = jobs.filter(j => j.state === 'active').length
  const tabs: { id: Tab; label: string }[] = [
    { id: 'launch', label: tr('Lancer', 'Launch') },
    { id: 'image', label: 'Image' },
    { id: 'jobs', label: `Jobs${scope === 'mine' && mineRunning ? ` (${mineRunning})` : ''}` },
    { id: 'farm', label: farm?.counts ? tr(`Farm (${farm.counts.free} libres)`, `Farm (${farm.counts.free} free)`) : 'Farm' },
    { id: 'advanced', label: tr('Avancé', 'Advanced') },
  ]

  return (
    <div style={{ display: 'flex', flexDirection: 'column', flex: 1, minHeight: 0 }}>
      <div className="page-toolbar">
        <PageTabs value={tab} tabs={tabs} onChange={setTab} />
      </div>

      <div style={{ flex: 1, minHeight: 0, overflowY: 'auto', padding: 16, display: 'flex', flexDirection: 'column', gap: 12 }}>
        {settings?.dry_run && (
          <Banner color="var(--warn)">{tr('Simulation : rien n\'est envoyé à la farm', 'Simulation: nothing is sent to the farm')}</Banner>
        )}
        {(farmProblem || jobsProblem) && <Banner color="var(--warn)">{farmProblem || jobsProblem}</Banner>}
        {teamWarning && <Banner color="var(--warn)">{teamWarning}</Banner>}
        {!settings ? <div style={hint}>{tr('Chargement...', 'Loading...')}</div> : (
          <>
            {tab === 'launch' && (
              <LaunchTab key={project} project={project} settings={settings} shots={shots} farm={farm}
                onSubmitted={() => { void loadJobs() }} />
            )}
            {tab === 'image' && <ImageTab key={project} project={project} shots={shots} />}
            {tab === 'jobs' && (
              <JobsTab project={project} jobs={jobs} dryRun={jobsDry} scope={scope} setScope={setScope}
                days={days} setDays={setDays} reload={() => { void loadJobs() }} />
            )}
            {tab === 'farm' && <FarmTab farm={farm} project={project} shares={farmShares} />}
            {tab === 'advanced' && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
                <DenoiseForm project={project} settings={settings} onSubmitted={() => { void loadJobs() }} />
                <AdvancedTab project={project} settings={settings} warning={warning} farm={farm} farmTeams={farmTeams}
                  onSaved={r => { applySettings(r); void loadFarm() }} />
              </div>
            )}
          </>
        )}
      </div>
    </div>
  )
}
