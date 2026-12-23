// SettingsPage.tsx - /settings, three scopes never mixed (retake 06, ADR 0046):
//   User    : the artist and this machine (UserSettings).
//   Projet  : the active project, shared by every artist (scope said before editing),
//             plus its artists (role) and the studio directory (every account: create, put
//             on the project or not, rename, delete).
//   Avance  : risky settings behind "Understand" (N8): project technique + publish
//             switches, Disque, Editeur de Template (moved from the Pipeline sidebar),
//             uninstall.
//   Doc     : the FLUX manual (FLUX_DOC, ADR 0049), embedded.
// Deep links: ?tab=user|project|advanced|doc&sub=settings|disk|templates. The old routes
// /advanced, /disk and /templates redirect here (App.tsx).

import { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { ClipboardList, Trash2, Users } from 'lucide-react'
import { Btn, SecTitle } from '../../components/shared/ui'
import { ExpandPicker } from '../../components/shared/ExpandPicker'
import { openWorkProfile } from '../../components/shared/WorkProfileDialog'
import { useSettings } from '../../hooks/useSettings'
import { readSession, writeSession } from '../../hooks/useSessionState'
import { useProject } from '../../ProjectContext'
import { AdvancedSettings } from '../AdvancedSettings'
import { DiskUsage } from '../DiskUsage'
import { TemplateEditor } from '../TemplateEditor'
import { DocTab } from './DocTab'
import { AdvancedConfirm, UninstallConfirm } from './SettingsDialogs'
import { UserSettings } from './UserSettings'
import { ProjectRoles } from './ProjectRoles'
import { StudioDirectory } from './StudioDirectory'
import { DiscordProjectSettings } from './DiscordSettings'
import { useTr } from '../../i18n'

type Tab = 'user' | 'project' | 'advanced' | 'doc'
type Sub = 'settings' | 'disk' | 'templates'
const TABS: { key: Tab; label: string; labelEn: string; hint: string; hintEn: string }[] = [
  { key: 'user',     label: 'User',   labelEn: 'User',     hint: 'Toi et ce poste', hintEn: 'You and this machine' },
  { key: 'project',  label: 'Projet', labelEn: 'Project',  hint: 'Le projet actif, pour tous ses artistes', hintEn: 'The active project, for all its artists' },
  { key: 'advanced', label: 'Avancé', labelEn: 'Advanced', hint: 'Réglages à risque (confirmation)', hintEn: 'Risky settings (confirmation)' },
  { key: 'doc',      label: 'Doc',    labelEn: 'Doc',      hint: 'Manuels de FLUX et des Flows', hintEn: 'FLUX and Flows manuals' },
]
const SUBS: { key: Sub; label: string; labelEn: string }[] = [
  { key: 'settings', label: 'Réglages', labelEn: 'Settings' }, { key: 'disk', label: 'Disque', labelEn: 'Disk' }, { key: 'templates', label: 'Éditeur de Template', labelEn: 'Template Editor' },
]
const UNLOCK_KEY = 'settings.advancedUnlocked'

export function SettingsPage() {
  const { tr } = useTr()
  const [params, setParams] = useSearchParams()
  const { settings } = useSettings()
  const tab = (TABS.some(t => t.key === params.get('tab')) ? params.get('tab') : 'user') as Tab
  const sub = (SUBS.some(s => s.key === params.get('sub')) ? params.get('sub') : 'settings') as Sub
  const [unlocked, setUnlocked] = useState(() => readSession<boolean>(UNLOCK_KEY) === true)
  const [asking, setAsking] = useState(false)
  // Avance (or a deep link to it) asks once per session.
  useEffect(() => { if (tab === 'advanced' && !unlocked) setAsking(true) }, [tab, unlocked])

  const go = (next: Tab, nextSub?: Sub) => setParams(nextSub ? { tab: next, sub: nextSub } : { tab: next }, { replace: true })

  return (
    <div style={{ flex: 1, display: 'flex', flexDirection: 'column', minHeight: 0 }}>
      <div className="page-toolbar" style={{ gap: 6 }}>
        {TABS.map(t => (
          <Btn key={t.key} sm primary={tab === t.key} ghost={tab !== t.key} title={tr(t.hint, t.hintEn)} onClick={() => go(t.key)}>{tr(t.label, t.labelEn)}</Btn>
        ))}
        {tab === 'advanced' && unlocked && <>
          <div style={{ width: 1, height: 18, background: 'var(--rule-2)', margin: '0 6px' }} />
          <ExpandPicker title="Section" value={sub} options={SUBS.map(s => ({ value: s.key, label: tr(s.label, s.labelEn) }))} onChange={v => go('advanced', v as Sub)} />
        </>}
      </div>

      {tab === 'doc' ? (
        <DocTab />
      ) : tab === 'advanced' && unlocked && sub !== 'settings' ? (
        // Disk and Template Editor keep their own full-page layout.
        <div style={{ flex: 1, minHeight: 0, display: 'flex', flexDirection: 'column' }}>
          {sub === 'disk' ? <DiskUsage /> : <TemplateEditor />}
        </div>
      ) : (
        <div style={{ flex: 1, overflowY: 'auto', padding: '16px 24px 24px' }}>
          {tab === 'user' && settings && <UserSettings username={settings.username ?? ''} />}
          {tab === 'project' && <ProjectTab />}
          {tab === 'advanced' && unlocked && <AdvancedTab />}
          {tab === 'advanced' && !unlocked && !asking && (
            <div style={{ fontSize: 11, color: 'var(--ink-3)' }}>
              {tr('Réglages avancés verrouillés.', 'Advanced settings locked.')} <Btn sm ghost onClick={() => setAsking(true)}>{tr('Déverrouiller', 'Unlock')}</Btn>
            </div>
          )}
        </div>
      )}

      {asking && createPortal(
        <AdvancedConfirm
          onCancel={() => { setAsking(false); if (!unlocked) go('user') }}
          onConfirm={() => { writeSession(UNLOCK_KEY, true); setUnlocked(true); setAsking(false) }}
        />, document.body)}
    </div>
  )
}

function ProjectTab() {
  const { tr } = useTr()
  const { project } = useProject()
  const navigate = useNavigate()
  // The project's artists and the studio directory are read again when one of them changes something.
  const [version, setVersion] = useState(0)
  const artistsChanged = () => setVersion(v => v + 1)
  if (!project) return <div style={{ fontSize: 11, color: 'var(--ink-4)' }}>{tr('Aucun projet actif : choisis-en un pour voir ses réglages.', 'No active project: pick one to see its settings.')}</div>
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 12, maxWidth: 760 }}>
      <div className="card" style={{ padding: '8px 12px', fontSize: 11, color: 'var(--ink-2)', lineHeight: 1.5, borderColor: 'var(--rule-3)' }}>
        {tr('Portée : projet', 'Scope: project')} <b>{project}</b>{tr('. Une modification ici s\'applique à tous les artistes du projet.', '. A change here applies to all the artists of the project.')}
      </div>
      <AdvancedSettings part="project" />
      <SecTitle>{tr('Profils de travail partagés', 'Shared work profiles')}</SecTitle>
      <div className="card" style={{ padding: '10px 12px', display: 'flex', alignItems: 'center', gap: 10 }}>
        <Users size={14} strokeWidth={1.75} color="var(--ink-3)" />
        <span style={{ flex: 1, fontSize: 11, color: 'var(--ink-2)' }}>{tr('Profils de rôle proposés à tout le projet (enregistrer, partager).', 'Role profiles offered to the whole project (save, share).')}</span>
        <Btn sm ghost onClick={openWorkProfile}>{tr('Ouvrir', 'Open')}</Btn>
      </div>
      <SecTitle>{tr('Départements et statuts', 'Departments and statuses')}</SecTitle>
      <div className="card" style={{ padding: '10px 12px', display: 'flex', alignItems: 'center', gap: 10 }}>
        <ClipboardList size={14} strokeWidth={1.75} color="var(--ink-3)" />
        <span style={{ flex: 1, fontSize: 11, color: 'var(--ink-2)' }}>{tr('Colonnes, statuts et dépendances du suivi : Production > Paramètres.', 'Columns, statuses and tracking dependencies: Production > Settings.')}</span>
        <Btn sm ghost onClick={() => navigate('/production')}>Production</Btn>
      </div>
      <ProjectRoles project={project} version={version} onChange={artistsChanged} />
      <StudioDirectory project={project} version={version} onChange={artistsChanged} />
      <DiscordProjectSettings project={project} />
      <div style={{ fontSize: 11.5, color: 'var(--ink-4)' }}>{tr('Unités USD, OCIO, variables d\'env et stockage des versions : onglet Avancé.', 'USD units, OCIO, env variables and version storage: Advanced tab.')}</div>
    </div>
  )
}

function AdvancedTab() {
  const { tr } = useTr()
  const [uninstall, setUninstall] = useState(false)
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 12, maxWidth: 760 }}>
      <AdvancedSettings part="advanced" />
      <SecTitle>{tr('Désinstaller', 'Uninstall')}</SecTitle>
      <div><Btn sm ghost onClick={() => setUninstall(true)} style={{ color: 'var(--err)' }}><Trash2 size={11} /> {tr('Désinstaller FLUX', 'Uninstall FLUX')}</Btn></div>
      {uninstall && createPortal(<UninstallConfirm onCancel={() => setUninstall(false)} />, document.body)}
    </div>
  )
}
