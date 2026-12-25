// AdvancedSettings — project.json of the active project and the publish switches of
// this machine (.tx, USD proxy, portable paths; decision D1). Every write is validated
// by the backend, nothing is saved on error.
// Retake 06: one form, two places in the Settings page.
//   part="project"  -> Settings > Projet : everyday project values (fps, resolution).
//   part="advanced" -> Settings > Avance (after typing "Understand", N8): USD units, OCIO,
//                      env, LIVE storage, actions graph, publish switches of this machine.
// Both parts load and save the whole project.json, so neither drops the other's values.

import { Fragment, useEffect, useState } from 'react'
import { AlertTriangle, ExternalLink, PackageCheck, RotateCcw, Save, Workflow } from 'lucide-react'
import { useNavigate } from 'react-router-dom'
import { api } from '../api/client'
import type { AdvancedProject, AdvancedSwitch } from '../api/client'
import { Btn, SecTitle } from '../components/shared/ui'
import { useProject } from '../ProjectContext'
import { useFlowRights } from './flow_editor/useFlowRights'
import { useTr } from '../i18n'

const errMsg = (e: unknown): string => (e instanceof Error ? e.message : String(e))
const mono = { fontFamily: 'var(--mono)', fontSize: 11 } as const
const inputStyle = {
  padding: '5px 8px', fontSize: 11, fontFamily: 'var(--mono)', background: 'var(--paper-2)', color: 'var(--ink)',
  border: '1px solid var(--rule-2)', borderRadius: 5, outline: 'none', boxSizing: 'border-box',
} as const

// A step the project added is read by the USD shots only when it has a place here.
const FLUX_SHOT_STEPS = ['layout', 'anim', 'fx', 'cfx', 'light', 'comp', 'render']
const STEP_PLACES = ['lighting', 'animation', 'layout']

const SWITCH_LABELS: Record<string, { label: string; help: string }> = {
  conform_tx:              { label: 'Textures .tx au publish', help: 'Un publish de texture écrit aussi un .tx mippé (OpenImageIO).' },
  conform_tx_colorconvert: { label: 'Convertir la couleur dans le .tx', help: 'Les maps couleur passent en linéaire dans le .tx (sinon espace source).' },
  proxy_usd:               { label: 'Proxy USD au publish', help: 'Un publish USD d\'asset écrit aussi une geo proxy allégée (purpose proxy).' },
  proxy_reduction:         { label: 'Réduction du proxy', help: 'Part des triangles retirée (0.9 = il en reste 10 %).' },
  publish_max_parallel:    { label: 'Publishs simultanés sur ce poste', help: 'Les suivants attendent leur tour. Défaut 10.' },
  publish_max_mbps:        { label: 'Débit max par publish (Mo/s)', help: '0 = pas de limite. À régler après mesure.' },
  portable_paths:          { label: 'Chemins portables $JOB', help: 'Le ROP publié garde sa sortie en $JOB/... : la scène ouvre sans FLUX.' },
  flows_hooks:             { label: 'Flows après publish', help: 'Un publish réussi peut lancer les flows actifs OnPublish. Non = aucun flow après publish.' },
  houdini_autosave_minutes: { label: 'Autosave FLUX Work Houdini (minutes)', help: '0 = pas d\'autosave. Copie locale de la scène tous les N minutes (3 copies tournantes), proposée à la reprise après un crash. Défaut 5.' },
  houdini_backup_keep_days: { label: 'Cleaner des backups Houdini (jours)', help: '0 = cleaner coupé. Les backups Houdini (backup/, *_bak*) et les copies d\'autosave plus vieux que N jours sont proposés au nettoyage (Disque, et panneau des Supervisors à 13h et 18h). Le plus récent de chaque scène reste. Défaut 14.' },
  flows_scheduler:        { label: 'Flows actifs sur ce poste', help: 'Horaires, nouveaux fichiers, conditions, scènes ouvertes. Pris en compte au prochain lancement de FLUX.' },
}
const SOURCE_LABEL: Record<string, string> = { page: 'réglé ici', lancement: 'variable au lancement', defaut: 'défaut' }

const SWITCH_LABELS_EN: Record<string, { label: string; help: string }> = {
  conform_tx:              { label: '.tx textures on publish', help: 'A texture publish also writes a mipmapped .tx (OpenImageIO).' },
  conform_tx_colorconvert: { label: 'Convert the color in the .tx', help: 'Color maps become linear in the .tx (otherwise source space).' },
  proxy_usd:               { label: 'USD proxy on publish', help: 'An asset USD publish also writes a light proxy geo (purpose proxy).' },
  proxy_reduction:         { label: 'Proxy reduction', help: 'Share of triangles removed (0.9 = 10 % left).' },
  publish_max_parallel:    { label: 'Simultaneous publishes on this machine', help: 'The next ones wait their turn. Default 10.' },
  publish_max_mbps:        { label: 'Max rate per publish (MB/s)', help: '0 = no limit. Set it after measuring.' },
  portable_paths:          { label: 'Portable $JOB paths', help: 'The published ROP keeps its output as $JOB/...: the scene opens without FLUX.' },
  flows_hooks:             { label: 'Flows after publish', help: 'A successful publish can start the active OnPublish flows. No = no flow after publish.' },
  houdini_autosave_minutes: { label: 'FLUX Work autosave in Houdini (minutes)', help: '0 = no autosave. Local copy of the scene every N minutes (3 rotating copies), offered for recovery after a crash. Default 5.' },
  houdini_backup_keep_days: { label: 'Houdini backup cleaner (days)', help: '0 = cleaner off. Houdini backups (backup/, *_bak*) and autosave copies older than N days are offered for cleanup (Disk, and the Supervisors panel at 1pm and 6pm). The most recent one of each scene stays. Default 14.' },
  flows_scheduler:        { label: 'Flows active on this machine', help: 'Schedules, new files, conditions, opened scenes. Applied at the next FLUX launch.' },
}
const SOURCE_LABEL_EN: Record<string, string> = { page: 'set here', lancement: 'variable at launch', defaut: 'default' }

function linesOf(obj: Record<string, string>): string {
  return Object.entries(obj).map(([k, v]) => `${k}=${v}`).join('\n')
}

function parseLines(text: string): Record<string, string> {
  const out: Record<string, string> = {}
  for (const raw of text.split('\n')) {
    const line = raw.trim()
    if (!line) continue
    const i = line.indexOf('=')
    if (i <= 0) continue
    out[line.slice(0, i).trim()] = line.slice(i + 1).trim()
  }
  return out
}

export function AdvancedSettings({ part = 'advanced' }: { part?: 'project' | 'advanced' }) {
  const { tr, lang } = useTr()
  const adv = part === 'advanced'
  const { project: activeProject } = useProject()
  const navigate = useNavigate()
  const flowRights = useFlowRights()
  const [proj, setProj] = useState<AdvancedProject | null>(null)
  const [switches, setSwitches] = useState<Record<string, AdvancedSwitch>>({})
  const [error, setError] = useState('')
  const [saved, setSaved] = useState('')
  const [busy, setBusy] = useState(false)
  // Project form (strings while editing, parsed at save).
  const [fps, setFps] = useState('')
  const [resW, setResW] = useState('')
  const [resH, setResH] = useState('')
  const [mpu, setMpu] = useState('')
  const [upAxis, setUpAxis] = useState('Y')
  const [ownSteps, setOwnSteps] = useState<string[]>([])
  const [addedSteps, setAddedSteps] = useState<Record<string, string>>({})
  const [ocio, setOcio] = useState('')
  const [envText, setEnvText] = useState('')
  const [threshold, setThreshold] = useState('')
  const [modesText, setModesText] = useState('')
  // Numeric switches (proxy_reduction, publish_max_*): text drafts by switch name.
  const [numDraft, setNumDraft] = useState<Record<string, string>>({})
  const draftsOf = (sw: Record<string, AdvancedSwitch>) => Object.fromEntries(
    Object.entries(sw).filter(([, s]) => typeof s.value === 'number').map(([k, s]) => [k, String(s.value)]))

  const load = () => {
    setError('')
    api.getAdvancedSettings(activeProject || undefined)
      .then(r => {
        setSwitches(r.switches)
        setNumDraft(draftsOf(r.switches))
        setProj(r.project)
        if (r.project) fill(r.project)
      })
      .catch(e => setError(errMsg(e)))
  }

  const fill = (p: AdvancedProject) => {
    const v = p.values
    setFps(String(v.fps ?? ''))
    setResW(String(v.resolution?.[0] ?? '')); setResH(String(v.resolution?.[1] ?? ''))
    setMpu(String(v.usd.meters_per_unit ?? '')); setUpAxis(v.usd.up_axis || 'Y')
    setAddedSteps(v.usd.added_steps)
    setOcio(v.ocio_config || '')
    setEnvText(linesOf(v.env || {}))
    setThreshold(String(v.storage.live_link_threshold_gb ?? ''))
    setModesText(linesOf(v.storage.live_mode || {}))
  }

  useEffect(load, [activeProject])
  useEffect(() => {
    setOwnSteps([])
    if (!activeProject) return
    api.getTokens(activeProject)
      .then(r => setOwnSteps((r.tokens?.step_shot ?? []).filter(step => !FLUX_SHOT_STEPS.includes(step))))
      .catch(e => setError(errMsg(e)))
  }, [activeProject])

  const placeStep = (step: string, place: string) => setAddedSteps(({ [step]: _former, ...others }) => (
    place ? { ...others, [step]: place } : others
  ))

  const saveProject = () => {
    if (!proj) return
    setBusy(true); setError(''); setSaved('')
    const values = {
      fps: Number(fps),
      resolution: [Number(resW), Number(resH)],
      usd: { meters_per_unit: Number(mpu), up_axis: upAxis, added_steps: addedSteps },
      ocio_config: ocio,
      env: parseLines(envText),
      storage: { live_link_threshold_gb: Number(threshold), live_mode: parseLines(modesText) },
    }
    api.putAdvancedProject(proj.name, values)
      .then(r => { setProj(r); fill(r); setSaved('project.json enregistre') })
      .catch(e => setError(errMsg(e)))
      .finally(() => setBusy(false))
  }

  const writeKit = (project: string) => {
    setBusy(true); setError(''); setSaved('')
    api.writeProjectKit(project)
      .then(r => setSaved(tr(`Kit écrit dans ${r.folder}`, `Kit written in ${r.folder}`)))
      .catch(e => setError(errMsg(e)))
      .finally(() => setBusy(false))
  }

  const saveSwitch = (name: string, value: boolean | number | null) => {
    setError(''); setSaved('')
    api.putAdvancedSwitches({ [name]: value })
      .then(r => { setSwitches(r); setNumDraft(draftsOf(r)); setSaved('Réglage appliqué') })
      .catch(e => setError(errMsg(e)))
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 12, maxWidth: 760 }}>
      {adv && <div style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 11, color: 'var(--ink-3)', lineHeight: 1.5 }}>
        <AlertTriangle size={14} strokeWidth={1.75} color="var(--warn)" style={{ flexShrink: 0 }} />
        {tr('Ces réglages changent la façon dont FLUX écrit les fichiers. Une valeur fausse peut casser les publishs du projet : ne modifie que ce que tu comprends.', 'These settings change the way FLUX writes files. A wrong value can break the project publishes: only change what you understand.')}
      </div>}
      {error && <div style={{ fontSize: 11, color: 'var(--err)', whiteSpace: 'pre-wrap' }}>{error}</div>}
      {saved && !error && <div style={{ fontSize: 11, color: 'var(--ok)' }}>{saved}</div>}

      <SecTitle>{proj ? tr(`${adv ? 'Technique du projet' : 'Projet'} ${proj.name} (project.json, tous les artistes)`, `${adv ? 'Project technique' : 'Project'} ${proj.name} (project.json, all artists)`) : tr('Projet', 'Project')}</SecTitle>
      {!proj && <div style={{ fontSize: 11, color: 'var(--ink-4)' }}>{tr('Aucun projet actif.', 'No active project.')}</div>}
      {proj && (
        <div className="card" style={{ padding: '10px 12px', display: 'grid', gridTemplateColumns: '200px 1fr', gap: '8px 12px', alignItems: 'center' }}>
          <span className="cap">{tr('Identifiant', 'Identifier')}</span>
          <span style={{ ...mono, color: 'var(--ink-4)' }}>{proj.project_id}</span>
          {!adv && <>
          <span className="cap">FPS</span>
          <input style={{ ...inputStyle, width: 90 }} value={fps} onChange={e => setFps(e.target.value)} />
          <span className="cap">{tr('Résolution', 'Resolution')}</span>
          <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
            <input style={{ ...inputStyle, width: 80 }} value={resW} onChange={e => setResW(e.target.value)} />
            <span style={{ color: 'var(--ink-4)' }}>x</span>
            <input style={{ ...inputStyle, width: 80 }} value={resH} onChange={e => setResH(e.target.value)} />
          </div>
          </>}
          {adv && <>
          <span className="cap">{tr('USD mètres par unité', 'USD meters per unit')}</span>
          <input style={{ ...inputStyle, width: 90 }} value={mpu} onChange={e => setMpu(e.target.value)} />
          <span className="cap">{tr('USD axe vertical', 'USD up axis')}</span>
          <select style={{ ...inputStyle, width: 90 }} value={upAxis} onChange={e => setUpAxis(e.target.value)}>
            <option value="Y">Y</option>
            <option value="Z">Z</option>
          </select>
          {ownSteps.map(step => <Fragment key={step}>
            <span className="cap">{tr(`Étape ${step} dans le plan USD`, `Step ${step} in the USD shot`)}</span>
            <select style={{ ...inputStyle, width: 160 }} value={addedSteps[step] ?? ''} onChange={e => placeStep(step, e.target.value)}>
              <option value="">{tr('Non', 'No')}</option>
              {STEP_PLACES.map(place => <option key={place} value={place}>{tr(`Oui, sous ${place}`, `Yes, under ${place}`)}</option>)}
            </select>
          </Fragment>)}
          <span className="cap">{tr('Config OCIO', 'OCIO config')}</span>
          <input style={inputStyle} value={ocio} onChange={e => setOcio(e.target.value)} placeholder={tr('vide = celle du logiciel', 'empty = the software one')} />
          <span className="cap">{tr('Variables d\'env (CLÉ=valeur)', 'Env variables (KEY=value)')}</span>
          <textarea style={{ ...inputStyle, minHeight: 54, resize: 'vertical' }} value={envText} onChange={e => setEnvText(e.target.value)} />
          <span className="cap">{tr('LIVE : lien au-dela de (Go)', 'LIVE: link above (GB)')}</span>
          <input style={{ ...inputStyle, width: 90 }} value={threshold} onChange={e => setThreshold(e.target.value)} />
          <span className="cap">{tr('LIVE : mode par extension', 'LIVE: mode per extension')}</span>
          <textarea
            style={{ ...inputStyle, minHeight: 54, resize: 'vertical' }} value={modesText}
            onChange={e => setModesText(e.target.value)}
            placeholder={tr(`.abc=link   (modes : ${proj.live_modes.join(', ')})`, `.abc=link (modes: ${proj.live_modes.join(', ')})`)}
          />
          </>}
          <span />
          <div style={{ display: 'flex', gap: 8 }}>
            <Btn sm primary disabled={busy} onClick={saveProject}><Save size={11} strokeWidth={2} /> {tr('Enregistrer project.json', 'Save project.json')}</Btn>
            <Btn sm ghost disabled={busy} onClick={() => proj && fill(proj)}><RotateCcw size={11} strokeWidth={2} /> {tr('Annuler les changements', 'Discard the changes')}</Btn>
          </div>
        </div>
      )}

      {adv && proj && <>
      <SecTitle>{tr('Produire sans FLUX', 'Working without FLUX')}</SecTitle>
      <div className="card" style={{ padding: '10px 12px', display: 'flex', alignItems: 'center', gap: 10 }}>
        <PackageCheck size={14} strokeWidth={1.75} color="var(--ink-3)" />
        <div style={{ flex: 1, minWidth: 0, fontSize: 11, color: 'var(--ink-3)', lineHeight: 1.5 }}>
          {tr(
            'Dossier _pipeline du projet : procédure, scripts pour publier et assembler, résolveur USD. À mettre à jour après une nouvelle version de FLUX.',
            'The _pipeline folder of the project: procedure, scripts to publish and assemble, USD resolver. Update it after a new FLUX version.',
          )}
        </div>
        <Btn sm ghost disabled={busy} onClick={() => writeKit(proj.name)}>{tr('Écrire le kit', 'Write the kit')}</Btn>
      </div>
      </>}

      {adv && <>
      <SecTitle>Actions (YAML)</SecTitle>
      <div className="card" style={{ padding: '10px 12px', display: 'flex', alignItems: 'center', gap: 10 }}>
        <Workflow size={14} strokeWidth={1.75} color="var(--ink-3)" />
        <div style={{ flex: 1, minWidth: 0 }}>
          <div style={{ fontSize: 11, color: 'var(--ink)' }}>Flows</div>
          <div style={{ fontSize: 11, color: 'var(--ink-4)', marginTop: 1 }}>
            {tr('Automatise des suites d’actions : publier, importer, prévenir, rendre.', 'Automate chains of actions: publish, import, notify, render.')}
          </div>
        </div>
        <Btn sm ghost disabled={!flowRights?.td} title={flowRights?.td ? undefined : tr('Coche TD dans ton profil', 'Tick TD in your profile')} onClick={() => {
          // Own window when Electron can open one, else the page in this window.
          if (window.electronAPI?.detachPage) window.electronAPI.detachPage('/action-graph')
          else navigate('/action-graph')
        }}>
          <ExternalLink size={11} strokeWidth={2} /> {tr('Ouvrir le graph', 'Open the graph')}
        </Btn>
      </div>

      <SecTitle>{tr('Publish (ce poste)', 'Publish (this machine)')}</SecTitle>
      <div className="card" style={{ padding: '6px 12px', display: 'flex', flexDirection: 'column' }}>
        {Object.entries(switches).map(([name, sw]) => {
          const meta = (lang === 'en' ? SWITCH_LABELS_EN : SWITCH_LABELS)[name] ?? { label: name, help: '' }
          const isBool = typeof sw.value === 'boolean'
          return (
            <div key={name} style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '7px 0', borderBottom: '1px solid var(--rule)' }}>
              <div style={{ flex: 1, minWidth: 0 }}>
                <div style={{ fontSize: 11, color: 'var(--ink)' }}>{meta.label}</div>
                <div style={{ fontSize: 11, color: 'var(--ink-4)', marginTop: 1 }}>
                  {meta.help} <span style={{ ...mono, fontSize: 10.5 }}>{sw.env}</span> · {(lang === 'en' ? SOURCE_LABEL_EN : SOURCE_LABEL)[sw.source] ?? sw.source}
                </div>
              </div>
              {isBool ? (
                <div style={{ display: 'flex', gap: 4 }}>
                  {[true, false].map(v => (
                    <Btn key={String(v)} sm ghost={sw.value !== v} primary={sw.value === v} onClick={() => saveSwitch(name, v)}>
                      {v ? tr('Oui', 'Yes') : tr('Non', 'No')}
                    </Btn>
                  ))}
                </div>
              ) : (
                <div style={{ display: 'flex', gap: 4, alignItems: 'center' }}>
                  <input style={{ ...inputStyle, width: 70 }} value={numDraft[name] ?? ''} onChange={e => setNumDraft(d => ({ ...d, [name]: e.target.value }))} />
                  <Btn sm ghost onClick={() => saveSwitch(name, Number(numDraft[name]))}>{tr('Appliquer', 'Apply')}</Btn>
                </div>
              )}
              <Btn sm ghost disabled={sw.saved === null || sw.saved === undefined} title={tr('Revenir au défaut', 'Back to default')} onClick={() => saveSwitch(name, null)}>
                <RotateCcw size={10} strokeWidth={2} />
              </Btn>
            </div>
          )
        })}
      </div>
      </>}
    </div>
  )
}
