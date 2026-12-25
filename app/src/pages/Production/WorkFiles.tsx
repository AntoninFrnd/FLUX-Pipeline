// WorkFiles: the saved scenes of a task (ADR 0103). A saved version is never opened
// itself: resuming opens its copy, named as the next version. The software saves its own open scene.

import { useEffect, useState } from 'react'
import * as Menu from '@radix-ui/react-dropdown-menu'
import { MoreHorizontal, Play } from 'lucide-react'
import { toast } from 'sonner'
import { api, type OpenedWork, type WorkSoftware, type WorkTask, type WorkVersion } from '../../api/client'
import { OpenInMenu, projectRelPath } from '../../components/shared/OpenInMenu'
import { useDccStatus } from '../../hooks/useDccStatus'
import { useTr } from '../../i18n'
import { DCC_STATUS_KEYS } from '../../lib/dccs'
import { launchSoftware, softwareReady } from '../../lib/launchSoftware'
import { softwareOfTask } from '../../lib/taskSoftware'
import { errorText, saveOpenScene, WORK_SOFTWARES, workPort, workQuestionText, workSoftwareLabel } from '../../lib/workScenes'
import { importTargets } from '../folder_manager/open_in'
import { ago } from '../tool_pages/links'

// The softwares FLUX has a starting scene for.
const STARTABLE: WorkSoftware[] = ['maya', 'houdini']
// The step whose starting scene, in Houdini, shows the assembled USD framed and lit.
const LOOKDEV = 'lookdev'

/** The button to work on the task; with *history*, the list of its saved scenes instead.
 *  *published*: the published files of the task, newest first, they tell its software while it has no saved scene.
 *  *assembledUsd*: the USD of the shot or asset, offered for import once a new scene is open. */
export function WorkFiles({ work, published = [], assembledUsd, history = false }: {
  work: WorkTask; published?: string[]; assembledUsd?: string; history?: boolean
}) {
  const { tr, lang } = useTr()
  const dcc = useDccStatus()
  const [versions, setVersions] = useState<WorkVersion[] | null>(null)
  const [error, setError] = useState('')
  const [comment, setComment] = useState('')
  const [busy, setBusy] = useState(false)
  const [reload, setReload] = useState(0)
  const workKey = JSON.stringify(work)

  useEffect(() => {
    let current = true
    api.getWorkVersions(JSON.parse(workKey) as WorkTask)
      .then(answer => { if (current) { setVersions(answer.versions); setError('') } })
      .catch(e => { if (current) setError(errorText(e)) })
    return () => { current = false }
  }, [workKey, reload])

  /** False when the artist gives up or when it fails: the reason is then on screen. */
  const openScene = async (loading: string, call: (confirmed: boolean) => Promise<OpenedWork>, confirmed = false): Promise<boolean> => {
    setBusy(true)
    const id = toast.loading(loading)
    try {
      const answer = await call(confirmed)
      if (!answer.opened) {
        toast.dismiss(id)
        const reasons = answer.questions.map(question => workQuestionText(tr, question)).join('\n')
        if (window.confirm(`${reasons}\n\n${tr('Continuer quand même ?', 'Go on anyway?')}`)) return await openScene(loading, call, true)
        return false
      }
      toast.success(tr(`Tu travailles dans ${answer.version}`, `You are working in ${answer.version}`), { id })
      setReload(n => n + 1)
      return true
    } catch (e) {
      toast.error(errorText(e), { id, duration: 10000 })
      return false
    } finally {
      setBusy(false)
    }
  }

  const isConnected = (software: WorkSoftware) => !!dcc[DCC_STATUS_KEYS[software]]?.connected

  const resume = ({ software, version }: WorkVersion, scenesOf = work) => {
    const launch = !isConnected(software)
    return openScene(tr(`Ouverture d'une copie de ${version}…`, `Opening a copy of ${version}…`),
      confirmed => api.resumeWork({ ...scenesOf, software, port: workPort(software), version, launch, confirmed }))
  }

  /** The software, open or started now. False when it does not start. */
  const openSoftware = async (software: WorkSoftware): Promise<boolean> => {
    if (isConnected(software)) return true
    const label = workSoftwareLabel(software)
    if (!await launchSoftware(software, label)) return false
    if (!STARTABLE.includes(software)) return true
    const id = toast.loading(tr(`${label} démarre, ta scène arrive ensuite…`, `${label} is starting, your scene comes next…`))
    const ready = await softwareReady(software)
    toast.dismiss(id)
    if (!ready) toast.error(tr(`${label} ne répond pas à FLUX`, `${label} does not answer FLUX`))
    return ready
  }

  /** The new scene is empty: one click brings in what the pipeline loads for this shot or asset. */
  const offerImport = async (software: WorkSoftware, usdFile: string) => {
    const { project } = work
    const rel = projectRelPath(project, usdFile)
    const dccStatus = { [DCC_STATUS_KEYS[software]]: { connected: true, port: workPort(software) ?? 0, color: '' } }
    const [usual] = importTargets({ project, rel, dccStatus, loadTargets: await api.getLoadTargets(project, rel) })
    if (!usual) return
    toast(work.shot ? tr('Importer le plan dans ta scène ?', 'Import the shot into your scene?')
      : tr("Importer l'asset dans ta scène ?", 'Import the asset into your scene?'),
      { duration: 30000, action: { label: tr('Importer', 'Import'), onClick: usual.run } })
  }

  const start = async (software: WorkSoftware, scenesOf = work) => {
    setBusy(true)
    try {
      if (!await openSoftware(software) || !STARTABLE.includes(software)) return
      const isOpen = await openScene(tr('Préparation de la scène…', 'Preparing the scene…'),
        confirmed => api.startWorkScene({ ...scenesOf, software, port: workPort(software), confirmed }))
      // The look test already shows it.
      if (isOpen && assembledUsd && scenesOf.task !== LOOKDEV) await offerImport(software, assembledUsd)
    } catch (e) {
      toast.error(errorText(e), { duration: 10000 })
    } finally {
      setBusy(false)
    }
  }

  const latestIn = (software: WorkSoftware) => versions?.find(version => version.software === software)

  /** Work on the task in *software*: its last scene there, else a new one. */
  const workIn = (software: WorkSoftware) => {
    const scene = latestIn(software)
    return scene ? resume(scene) : start(software)
  }

  /** Look at the asset or the shot in Houdini: the last look test, else a new one. */
  const testLook = async () => {
    const lookdev = { ...work, task: LOOKDEV }
    try {
      const { versions: tests } = await api.getWorkVersions(lookdev)
      const last = tests.find(version => version.software === 'houdini')
      await (last ? resume(last, lookdev) : start('houdini', lookdev))
    } catch (e) {
      toast.error(errorText(e), { duration: 10000 })
    }
  }

  const whatOpens = (software: WorkSoftware): string => {
    const scene = latestIn(software)
    if (scene) return [scene.version, ago(scene.date, lang)].filter(Boolean).join(' · ')
    return STARTABLE.includes(software) ? tr('nouvelle scène', 'new scene') : tr('vide', 'empty')
  }

  const save = async (software: WorkSoftware) => {
    setBusy(true)
    if (await saveOpenScene(tr, work, software, comment)) {
      setComment('')
      setReload(n => n + 1)
    }
    setBusy(false)
  }

  const connected = WORK_SOFTWARES.filter(software => isConnected(software.key))
  const latest = versions?.[0]
  const usual = latest?.software ?? softwareOfTask(work.task, published)
  const others = WORK_SOFTWARES.filter(software => software.key !== usual)
  // The software of the last scene when it is open, else every open one.
  const ofLatest = connected.filter(software => software.key === latest?.software)
  const savable = ofLatest.length ? ofLatest : connected

  if (history) {
    if (!versions?.length) return <p className="task-empty">{error || tr('Aucune scène sauvée', 'No saved scene')}</p>
    return versions.map(v => (
      <div key={`${v.software}-${v.version}`} title={v.comment || v.scene} style={_row}>
        <strong style={{ fontFamily: 'var(--mono)' }}>{v.version}</strong>
        <span>{workSoftwareLabel(v.software)}</span>
        <span style={_details}>{[v.author, (v.date ?? '').slice(0, 10), v.comment].filter(Boolean).join(' · ')}</span>
        <button className="task-btn" disabled={busy} onClick={() => void resume(v)}>{tr('Reprendre', 'Resume')}</button>
        <OpenInMenu compact project={work.project} relPath={projectRelPath(work.project, v.scene)} label={tr('Importer', 'Import')} />
      </div>
    ))
  }
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
      {error && <div style={_hint}>{error}</div>}
      {versions && (
        <div className="task-open">
          <button className="task-go" disabled={busy} onClick={() => void workIn(usual)}
            title={latest
              ? tr('Ouvre une copie, nommée comme la version suivante', 'Opens a copy, named as the next version')
              : tr('Scène neuve aux images du projet, sauvée tout de suite', 'New scene on the project frames, saved right away')}>
            <Play size={15} strokeWidth={1.75} />
            <span>
              <strong>{latest ? tr('Reprendre ma scène', 'Resume my scene') : tr(`Ouvrir ${workSoftwareLabel(usual)}`, `Open ${workSoftwareLabel(usual)}`)}</strong>
              <small>{latest ? `${workSoftwareLabel(usual)} · ${whatOpens(usual)}` : whatOpens(usual)}</small>
            </span>
          </button>
          <Menu.Root modal={false}>
            <Menu.Trigger className="task-go" disabled={busy} title={tr('Ouvrir avec…', 'Open with…')} aria-label={tr('Ouvrir avec un autre logiciel', 'Open with another software')}>
              <MoreHorizontal size={15} strokeWidth={1.75} />
            </Menu.Trigger>
            <Menu.Portal>
              <Menu.Content className="production-context-menu" align="end" sideOffset={4} collisionPadding={10}>
                <Menu.Label style={_menuTitle}>{tr('Ouvrir avec', 'Open with')}</Menu.Label>
                {others.map(({ key, label }) => (
                  <Menu.Item key={key} className="production-menu-item" onSelect={() => void workIn(key)}>
                    <span style={{ flex: 1 }}>{label}</span>
                    <small style={{ color: 'var(--ink-3)' }}>{whatOpens(key)}</small>
                  </Menu.Item>
                ))}
                {(work.name || work.shot) && (
                  <>
                    <Menu.Separator className="production-menu-separator" />
                    <Menu.Item className="production-menu-item" onSelect={() => void testLook()}
                      title={tr("L'USD assemblé, cadré et éclairé", 'The assembled USD, framed and lit')}>
                      <span style={{ flex: 1 }}>{tr('Test lookdev', 'Look test')}</span>
                      <small style={{ color: 'var(--ink-3)' }}>Houdini</small>
                    </Menu.Item>
                  </>
                )}
              </Menu.Content>
            </Menu.Portal>
          </Menu.Root>
        </div>
      )}

      {savable.length > 0 && (
        <div className="task-actions">
          <input value={comment} onChange={e => setComment(e.target.value)} style={_comment}
            placeholder={tr('Commentaire', 'Comment')} aria-label={tr('Commentaire de la version sauvée', 'Comment of the saved version')} />
          {savable.map(({ key, label }) => (
            <button key={key} className="task-btn" disabled={busy} onClick={() => void save(key)}
              title={tr(`Sauver la scène ouverte dans ${label} en nouvelle version`, `Save the scene open in ${label} as a new version`)}>
              {tr(`Sauver ${label}`, `Save ${label}`)}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}

const _menuTitle: React.CSSProperties = { padding: '4px 8px', fontSize: 11, color: 'var(--ink-3)' }
const _hint: React.CSSProperties = { fontSize: 11, color: 'var(--ink-4)', lineHeight: 1.45 }
const _row: React.CSSProperties = { display: 'flex', alignItems: 'center', gap: 8, padding: '3px 0', fontSize: 11, color: 'var(--ink-2)' }
const _details: React.CSSProperties = {
  flex: 1, minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', color: 'var(--ink-4)',
}
const _comment: React.CSSProperties = {
  height: 30, boxSizing: 'border-box', padding: '0 8px', borderRadius: 6, border: '1px solid var(--rule-2)', background: 'var(--paper)',
  color: 'var(--ink)', fontFamily: 'var(--sans)', fontSize: 11,
}
