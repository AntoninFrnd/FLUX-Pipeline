// CreateMenu - the one "Create" button of a Production toolbar (retake 05): a click
// lists what can really be created in this mode (Shot / Sequence, or Asset / Group)
// and opens NewProductionDialog on that type. The creation fields stay in the dialog
// (same validations and defaults), never exposed permanently.

import { useState } from 'react'
import * as Menu from '@radix-ui/react-dropdown-menu'
import * as Dialog from '@radix-ui/react-dialog'
import { ChevronDown, Plus, X } from 'lucide-react'
import { api } from '../../api/client'
import { useProject } from '../../ProjectContext'
import { ProjectSettingsDialog } from './ProjectSettingsDialog'
import './tracking.css'
import { useTr } from '../../i18n'   // dialog styles, also needed when opened from the Folder Manager

export type CreateKind = 'shot' | 'seq' | 'asset' | 'group'

const LABEL: Record<CreateKind, string> = { shot: 'Shot', seq: 'Séquence', asset: 'Asset', group: 'Groupe' }
const LABEL_EN: Record<CreateKind, string> = { shot: 'Shot', seq: 'Sequence', asset: 'Asset', group: 'Group' }

export function CreateMenu({ mode, hasSequences, onCreate }: {
  mode: 'asset' | 'shot'
  hasSequences: boolean
  onCreate: (kind: CreateKind) => void
}) {
  const { tr } = useTr()
  const kinds: CreateKind[] = mode === 'shot' ? ['shot', 'seq'] : ['asset', 'group']
  const [newProject, setNewProject] = useState(false)
  // The page is under a CSS zoom: a menu mounted in body is placed with unzoomed coordinates and leaves the
  // window on the right. Mounted here, it shares the zoom of its button.
  const [menuHost, setMenuHost] = useState<HTMLSpanElement | null>(null)
  return (<>
    <span ref={setMenuHost} style={{ display: 'contents' }} />
    <Menu.Root modal={false}>
      <Menu.Trigger asChild>
        <button type="button" className="production-create-trigger" aria-label="Create">
          <Plus size={13} /> Create <ChevronDown size={12} />
        </button>
      </Menu.Trigger>
      <Menu.Portal container={menuHost}>
        <Menu.Content className="production-context-menu" align="start" sideOffset={4} collisionPadding={10}>
          {kinds.map(kind => {
            const blocked = kind === 'shot' && !hasSequences
            return (
              <Menu.Item key={kind} className="production-menu-item" disabled={blocked} onSelect={() => onCreate(kind)}
                title={blocked ? tr("Crée d'abord une séquence", 'Create a sequence first') : undefined}>
                {tr(LABEL[kind], LABEL_EN[kind])}{blocked && <span style={{ marginLeft: 'auto', color: 'var(--ink-4)', fontSize: 11 }}>{tr('séquence requise', 'sequence required')}</span>}
              </Menu.Item>
            )
          })}
          <Menu.Separator style={{ height: 1, background: 'var(--rule)', margin: '4px 0' }} />
          <Menu.Item className="production-menu-item" onSelect={() => setNewProject(true)}>{tr('Projet', 'Project')}</Menu.Item>
        </Menu.Content>
      </Menu.Portal>
    </Menu.Root>
    {newProject && <NewProjectDialog onClose={() => setNewProject(false)} />}
  </>)
}

// A new project (it creates the project folders on disk), then its advanced settings,
// then switches to it (switching unmounts the Production menu). Also used by the root
// of the Folder Manager; onDone runs once the project is created.
export function NewProjectDialog({ onClose, onDone }: { onClose: () => void; onDone?: () => void }) {
  const { tr } = useTr()
  const { setProject, refreshProjects } = useProject()
  const [name, setName] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [created, setCreated] = useState('')
  const create = async () => {
    const clean = name.trim()
    if (!clean) return
    setBusy(true); setError('')
    try {
      const r = await api.createProject(clean)
      await refreshProjects()
      setCreated(r.name)
    } catch (e) { setError(e instanceof Error ? e.message : String(e)) } finally { setBusy(false) }
  }
  if (created) return <ProjectSettingsDialog project={created} creating onClose={() => { onClose(); setProject(created); onDone?.() }} />
  return (
    <Dialog.Root open onOpenChange={open => { if (!open && !busy) onClose() }}><Dialog.Portal><Dialog.Overlay className="production-dialog-overlay" /><Dialog.Content className="production-dialog">
      <div className="production-dialog-heading"><Dialog.Title>{tr('Nouveau projet', 'New project')}</Dialog.Title><Dialog.Close disabled={busy} aria-label={tr('Fermer', 'Close')}><X size={16} /></Dialog.Close></div>
      <Dialog.Description>{tr('Crée le projet et ses dossiers, puis l\'ouvre.', 'Creates the project and its folders, then opens it.')}</Dialog.Description>
      <input autoFocus value={name} disabled={busy} placeholder={tr('Nom du projet', 'Project name')} onChange={e => setName(e.target.value)}
        onKeyDown={e => { if (e.key === 'Enter') void create() }} style={{ width: '100%', marginTop: 10 }} />
      {error && <div style={{ fontSize: 11, color: 'var(--err)', marginTop: 6 }}>{error}</div>}
      <div style={{ display: 'flex', justifyContent: 'flex-end', marginTop: 12 }}><button className="btn primary" disabled={busy || !name.trim()} onClick={() => void create()}>{tr('Créer le projet', 'Create the project')}</button></div>
    </Dialog.Content></Dialog.Portal></Dialog.Root>
  )
}
