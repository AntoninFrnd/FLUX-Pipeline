// WorkProfileDialog.tsx - the one place where work profiles are managed (ADR 0042, 0043).
// A profile presets the Production Show columns and the activity notifications; both stay
// editable by hand where they live (Production > Show, bell > Notifications).
// Opened from Settings, the Launcher context menu, Show and the bell through openWorkProfile().

import { useEffect, useState } from 'react'
import * as Dialog from '@radix-ui/react-dialog'
import { Check, RotateCcw, Share2, Trash2, UserRound, X } from 'lucide-react'
import { useWorkProfile } from '../../WorkProfileContext'
import { useEnabledDccs } from '../../hooks/useEnabledDccs'
import { SOFTWARE } from '../../lib/dccs'
import {
  BUILTIN_PROFILES, NOTIFY_OPTIONS, PUBLISHER_SOFTS, START_PAGES, joinDepartments, joinSoftwares, splitDepartments, splitSoftwares,
  type ProfileRef, type WorkPrefs, type WorkProfile,
} from '../../lib/workProfiles'
import { DEFAULT_DEPARTMENTS } from '../../pages/Production/tracking'
import './workProfile.css'
import { useTr } from '../../i18n'

const OPEN_EVENT = 'flux:open-work-profile'

export function openWorkProfile() {
  window.dispatchEvent(new Event(OPEN_EVENT))
}

const PREF_LABELS: Record<keyof WorkPrefs, string> = {
  startPage: 'Page de démarrage',
  launcher: 'Launcher',
  publisherSoft: 'Logiciel du Publisher',
  productionDepartments: 'Production · colonnes de Show',
  softwares: 'Logiciels affichés',
  notifyMention: 'Mentions',
  notifyFollowed: 'Tâches suivies',
  notifyPublish: 'Publishs du projet',
  notifyComment: 'Commentaires du projet',
  notifyError: 'Erreurs',
}

const PREF_LABELS_EN: Record<keyof WorkPrefs, string> = {
  startPage: 'Start page',
  launcher: 'Launcher',
  publisherSoft: 'Publisher software',
  productionDepartments: 'Production · Show columns',
  softwares: 'Software shown',
  notifyMention: 'Mentions',
  notifyFollowed: 'Followed tasks',
  notifyPublish: 'Project publishes',
  notifyComment: 'Project comments',
  notifyError: 'Errors',
}

const DEPARTMENT_GROUPS = (['shot', 'asset'] as const).map(scope => ({
  scope, label: scope === 'shot' ? 'Shots' : 'Assets',
  names: DEFAULT_DEPARTMENTS.filter(d => d.scope === scope).map(d => d.name.toUpperCase()),
}))

const DISPLAY_NAMES: Record<string, string> = Object.fromEntries(DEFAULT_DEPARTMENTS.map(d => [d.name.toUpperCase(), d.name]))

function DepartmentChips({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const { tr } = useTr()
  const picked = splitDepartments(value)
  const known = DEPARTMENT_GROUPS.flatMap(g => g.names)
  const extra = picked.filter(n => !known.includes(n))
  const toggle = (name: string) => onChange(joinDepartments(picked.includes(name) ? picked.filter(n => n !== name) : [...picked, name]))
  const chip = (name: string) => <button key={name} role="checkbox" aria-checked={picked.includes(name)} data-on={picked.includes(name) || undefined} onClick={() => toggle(name)}>{DISPLAY_NAMES[name] ?? name.charAt(0) + name.slice(1).toLowerCase()}</button>
  return <div className="work-profile-departments">
    <div className="work-profile-seg"><button role="checkbox" aria-checked={!picked.length} data-on={!picked.length || undefined} onClick={() => onChange('')}>{tr('Toutes', 'All')}</button></div>
    {DEPARTMENT_GROUPS.map(g => <div key={g.scope} className="work-profile-seg"><span className="work-profile-seg-label">{g.label}</span>{g.names.map(chip)}</div>)}
    {extra.length > 0 && <div className="work-profile-seg"><span className="work-profile-seg-label">{tr('Projet', 'Project')}</span>{extra.map(chip)}</div>}
  </div>
}

// Only the software enabled in Settings > Logiciels can be picked; a stored key that is
// disabled there stays in the value (another machine or user may enable it).
function SoftwareChips({ value, onChange, isEnabled }: { value: string; onChange: (v: string) => void; isEnabled: (key: string) => boolean }) {
  const { tr } = useTr()
  const picked = splitSoftwares(value)
  const offered = SOFTWARE.filter(s => isEnabled(s.key))
  const all = !picked.some(k => offered.some(s => s.key === k))
  const toggle = (key: string) => onChange(joinSoftwares(picked.includes(key) ? picked.filter(k => k !== key) : [...picked, key]))
  return <div className="work-profile-departments">
    <div className="work-profile-seg">
      <button role="checkbox" aria-checked={all} data-on={all || undefined} onClick={() => onChange('')}>{tr('Tous', 'All')}</button>
      {offered.map(s => <button key={s.key} role="checkbox" aria-checked={picked.includes(s.key)} data-on={picked.includes(s.key) || undefined} onClick={() => toggle(s.key)}>{s.name}</button>)}
    </div>
  </div>
}

function ProfileGroup({ title, profiles, source, active, onApply, onDelete, empty }: {
  title: string; profiles: WorkProfile[]; source: ProfileRef['source']; active: ProfileRef
  onApply: (ref: ProfileRef) => void; onDelete?: (ref: ProfileRef) => void; empty?: string
}) {
  const { tr } = useTr()
  return <div className="work-profile-group">
    <div className="cap">{title}</div>
    {profiles.length === 0 && empty && <p className="work-profile-empty">{empty}</p>}
    {profiles.map(p => {
      const on = active.source === source && active.id === p.id
      return <div key={p.id} className="work-profile-item" data-on={on || undefined}>
        <button onClick={() => onApply({ source, id: p.id })} aria-pressed={on}>{on ? <Check size={13} /> : <span style={{ width: 13 }} />}{tr(p.name, p.nameEn ?? p.name)}</button>
        {onDelete && <button className="work-profile-icon" aria-label={tr(`Supprimer ${p.name}`, `Delete ${p.name}`)} title={tr('Supprimer', 'Delete')} onClick={() => onDelete({ source, id: p.id })}><Trash2 size={12} /></button>}
      </div>
    })}
  </div>
}

export function WorkProfileDialog() {
  const { tr } = useTr()
  const wp = useWorkProfile()
  const { isEnabled: isDccEnabled } = useEnabledDccs()
  const [open, setOpen] = useState(false)
  const [name, setName] = useState('')
  const [confirmDelete, setConfirmDelete] = useState<ProfileRef | null>(null)

  useEffect(() => {
    const show = () => setOpen(true)
    window.addEventListener(OPEN_EVENT, show)
    return () => window.removeEventListener(OPEN_EVENT, show)
  }, [])
  useEffect(() => { if (open) setName(wp.active.source === 'builtin' ? '' : wp.activeProfile?.name ?? '') }, [open]) // eslint-disable-line react-hooks/exhaustive-deps

  const { prefs, setPref, modified } = wp
  const dot = (key: keyof WorkPrefs) => modified.includes(key) ? <span className="work-profile-dot" title={tr('Différent du profil', 'Differs from the profile')} /> : null
  const deleting = confirmDelete && (confirmDelete.source === 'project' ? wp.projectProfiles : wp.customProfiles).find(p => p.id === confirmDelete.id)

  return <Dialog.Root open={open} onOpenChange={setOpen}>
    <Dialog.Portal>
      <Dialog.Overlay className="work-profile-overlay" />
      <Dialog.Content className="work-profile-dialog" aria-describedby={undefined}>
        <div className="work-profile-heading">
          <Dialog.Title><UserRound size={15} />{tr('Profil de travail', 'Work profile')}</Dialog.Title>
          <Dialog.Close aria-label={tr('Fermer', 'Close')}><X size={16} /></Dialog.Close>
        </div>
        <p className="work-profile-intro">
          {tr('Un profil pré-règle votre vue Production (colonnes de Show) et vos notifications d\'activité, ainsi que la page d\'accueil, les logiciels affichés et le Publisher. Tout reste modifiable à la main : Production > Show, cloche > Notifications. Le profil suit votre utilisateur sur tous les postes.', 'A profile presets your Production view (Show columns) and your activity notifications, as well as the home page, the software shown and the Publisher. Everything can still be changed by hand: Production > Show, bell > Notifications. The profile follows your user on every machine.')}
        </p>
        <div className="work-profile-body">
          <div className="work-profile-list">
            <ProfileGroup title="FLUX" profiles={BUILTIN_PROFILES} source="builtin" active={wp.active} onApply={wp.applyProfile} />
            <ProfileGroup title={wp.project ? tr(`Projet ${wp.project}`, `Project ${wp.project}`) : tr('Projet', 'Project')} profiles={wp.projectProfiles} source="project" active={wp.active}
              onApply={wp.applyProfile} onDelete={setConfirmDelete} empty={tr('Aucun profil partagé.', 'No shared profile.')} />
            <ProfileGroup title={tr('Mes profils', 'My profiles')} profiles={wp.customProfiles} source="user" active={wp.active}
              onApply={wp.applyProfile} onDelete={setConfirmDelete} empty={tr('Aucun profil enregistré.', 'No saved profile.')} />
          </div>
          <div className="work-profile-prefs">
            <div className="work-profile-current">
              <span>{wp.activeProfile ? tr(wp.activeProfile.name, wp.activeProfile.nameEn ?? wp.activeProfile.name) : tr('Profil introuvable', 'Profile not found')}</span>
              {modified.length > 0 && <><span className="work-profile-modified">{tr('modifié', 'changed')}</span>
                <button onClick={wp.resetToProfile}><RotateCcw size={12} />{tr('Revenir au profil', 'Back to the profile')}</button></>}
            </div>
            <label>{tr(PREF_LABELS.startPage, PREF_LABELS_EN.startPage)}{dot('startPage')}
              <select value={prefs.startPage} onChange={e => setPref('startPage', e.target.value as WorkPrefs['startPage'])}>
                {START_PAGES.map(p => <option key={p.value} value={p.value}>{tr(p.label, p.labelEn ?? p.label)}</option>)}
              </select>
            </label>
            <div className="work-profile-field">{tr(PREF_LABELS.softwares, PREF_LABELS_EN.softwares)}{dot('softwares')}
              <SoftwareChips value={prefs.softwares} onChange={v => setPref('softwares', v)} isEnabled={isDccEnabled} />
              <small>{tr('Launcher, barre d\'état, Publisher et Shelf. Limité aux logiciels activés dans Settings > Logiciels.', 'Launcher, status bar, Publisher and Shelf. Limited to the software enabled in Settings > Software.')}</small>
            </div>
            <label>{tr(PREF_LABELS.publisherSoft, PREF_LABELS_EN.publisherSoft)}{dot('publisherSoft')}
              <select value={prefs.publisherSoft} onChange={e => setPref('publisherSoft', e.target.value)}>
                <option value="">{tr('Par défaut (Maya)', 'Default (Maya)')}</option>
                {/* Only the software enabled in Settings > Logiciels (+ local file). */}
                {PUBLISHER_SOFTS.filter(n => { const key = SOFTWARE.find(x => x.name === n)?.key; return !key || isDccEnabled(key) || n === prefs.publisherSoft })
                  .map(s => <option key={s} value={s}>{s === 'Fichier local' ? tr(s, 'Local file') : s}</option>)}
              </select>
            </label>
            {/* The launcher has a single mode since ADR 0044 (logo + Play menu): the old
                compact / full pref is kept in stored profiles but no longer offered. */}
            <div className="work-profile-field">{tr(PREF_LABELS.productionDepartments, PREF_LABELS_EN.productionDepartments)}{dot('productionDepartments')}
              <DepartmentChips value={prefs.productionDepartments} onChange={v => setPref('productionDepartments', v)} />
              <small>{tr('Un mode sans département coché affiche toutes ses colonnes.', 'A mode with no department ticked shows all its columns.')}</small>
            </div>
            <div className="work-profile-field">{tr('Notifications d\'activité', 'Activity notifications')}
              {NOTIFY_OPTIONS.map(o => <label key={o.key} className="work-profile-check" title={tr(o.hint, o.hintEn)}>
                <input type="checkbox" checked={prefs[o.key]} onChange={e => setPref(o.key, e.target.checked)} />
                {tr(o.label, o.labelEn)}<small>{tr(o.hint, o.hintEn)}</small>{dot(o.key)}
              </label>)}
            </div>
          </div>
        </div>
        <div className="work-profile-save">
          <input aria-label={tr('Nom du profil', 'Profile name')} placeholder={tr('Nom du profil…', 'Profile name…')} value={name} maxLength={40} onChange={e => setName(e.target.value)}
            onKeyDown={e => { if (e.key === 'Enter' && name.trim()) wp.saveAsUser(name) }} />
          <button disabled={!name.trim()} onClick={() => wp.saveAsUser(name)}>{tr('Enregistrer dans mes profils', 'Save to my profiles')}</button>
          <button disabled={!name.trim() || !wp.project} title={wp.project ? tr(`Visible par tous les artistes de ${wp.project}`, `Visible to all the artists of ${wp.project}`) : tr('Aucun projet actif', 'No active project')}
            onClick={() => void wp.shareToProject(name)}><Share2 size={12} />{tr('Partager au projet', 'Share with the project')}</button>
        </div>
      </Dialog.Content>
    </Dialog.Portal>
    <Dialog.Root open={!!deleting} onOpenChange={o => { if (!o) setConfirmDelete(null) }}>
      <Dialog.Portal>
        <Dialog.Overlay className="work-profile-overlay" />
        <Dialog.Content className="work-profile-dialog work-profile-confirm">
          <Dialog.Title>{tr('Supprimer le profil ?', 'Delete the profile?')}</Dialog.Title>
          <Dialog.Description>
            {deleting?.name}{confirmDelete?.source === 'project' ? tr(` sera retiré pour tous les artistes de ${wp.project}.`, ` will be removed for all the artists of ${wp.project}.`) : tr(' sera retiré de vos profils.', ' will be removed from your profiles.')} {tr('Votre configuration en cours est conservée.', 'Your current configuration is kept.')}
          </Dialog.Description>
          <div className="work-profile-actions">
            <Dialog.Close>{tr('Annuler', 'Cancel')}</Dialog.Close>
            <button onClick={() => { if (confirmDelete) void wp.deleteProfile(confirmDelete); setConfirmDelete(null) }}>{tr('Supprimer', 'Delete')}</button>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  </Dialog.Root>
}
