// TopBar.tsx — top bar of the Flows editor (03_EDITEUR §1, 44 px), like a DCC file menu
// (ADR 0058): File > New, Open (flows by category: Pipe = shipped + team, Project, Perso),
// Save, Save as, Save and Increment, Migrate v1 actions (Team TD). Then the network tools
// (backdrop, subnet, sticky note), the view toggles (background dots, wire style), search
// and search. P2: Run (the open document, no version created), Essai a blanc (the saved
// file), Stop, and the Runs dock toggle (03_EDITEUR §7).
// P4: File > Versions (and a click on the version tag) opens VersionsDialog; Backdrop
// (Ctrl+G) and Note work; the old editor is no longer here (Parametres avances, until P8).
// P4: tag "modifie" while the document differs from the saved one, "lecture seule" where it
// cannot be saved (reason in the tooltip), Layout arranges the graph (one undo entry).
// Problems button (errors / warnings of the validation, toggles the dock) and the
// "invalide" badge (.tag.err) while the document has errors (03 §5).
// P5: Activer opens ActivationDialog; tag "actif vN", and "vM non activee" when a newer
// version exists (03 §6: the active version keeps running until the next activation).
// P6c: Bridges opens BridgesDialog (extension bridges).

import { useState } from 'react'
import * as Menu from '@radix-ui/react-dropdown-menu'
import { ArrowRightLeft, ArrowUpFromLine, ChevronDown, Copy, Pencil, Trash2, ChevronRight, FilePlus, FlaskConical, FolderOpen, Grid3x3, History, ListChecks, Play, Save, Spline, Square, BoxSelect, StickyNote, Boxes, LayoutGrid, CircleX, TriangleAlert, Power, Plug } from 'lucide-react'
import type { FlowCategory, FlowScope } from './types'
import { useTr } from './useTr'
import './flow_editor.css'

export interface FlowListEntry { name: string; scope: FlowScope; category: FlowCategory; legacy: boolean; shadowed: boolean }

export interface FileActions {
  onNew: () => void
  onOpen: (entry: FlowListEntry) => void
  onSave: () => void
  onSaveAs: () => void
  onIncrement: () => void
  onMigrate: () => void
  // ADR 0069: right click on a flow of Open, and the same operations for the open flow.
  onFlowMenu: (entry: FlowListEntry, x: number, y: number) => void
  onManage: (op: 'duplicate' | 'rename' | 'move' | 'delete') => void
  manageBlocked: (op: 'duplicate' | 'rename' | 'move' | 'delete') => string | null
}

export interface RunActions {
  running: boolean
  runBlocked?: string         // why Run is greyed (no box, no flow...)
  dryBlocked?: string         // why Essai a blanc is greyed
  runsOpen: boolean
  onRun: () => void
  onDry: () => void
  onStop: () => void
  onToggleRuns: () => void
}

export interface ActivationInfo { active: boolean; activeVersion: number | null; current: number; onOpen: () => void }

export interface ProblemsInfo { errors: number; warnings: number; state: 'idle' | 'checking' | 'ok' | 'down'; open: boolean; onToggle: () => void }

export function TopBar({ flows, current, scope, version, legacy, dirty, showPerso, saveBlocked, canMigrate, search, dots, straight, actions, run, problems, activation, trail, onCrumb, onSearch, onToggleDots, onToggleWires, onLayout, onBackdrop, onNote, onVersions, onBridges }: {
  flows: FlowListEntry[]
  current: string
  scope?: FlowScope
  version?: number
  legacy: boolean
  dirty: boolean
  showPerso: boolean
  saveBlocked?: string        // why Save / Increment are greyed (no box, shipped flow...)
  canMigrate: boolean
  search: string
  dots: boolean
  straight: boolean
  actions: FileActions
  run: RunActions
  problems: ProblemsInfo
  activation?: ActivationInfo
  trail?: string[]             // flows we entered a DCC node from (breadcrumb, P6a)
  onCrumb?: (index: number) => void
  onSearch: (s: string) => void
  onToggleDots: () => void
  onToggleWires: () => void
  onLayout: () => void
  onBackdrop: () => void
  onNote: () => void
  onVersions: () => void
  onBridges?: () => void       // P6c: Flows > Bridges (extension bridges)
}) {
  const { tr } = useTr()
  const groups: { key: FlowCategory; label: string }[] = [
    { key: 'pipe', label: tr('Pipe', 'Pipe') },
    { key: 'project', label: tr('Projet', 'Project') },
    ...(showPerso ? [{ key: 'perso' as const, label: tr('Perso', 'Personal') }] : []),
    { key: 'examples', label: tr('Exemples (lecture seule : clic droit > Dupliquer)', 'Examples (read only: right click > Duplicate)') },
  ]
  const [fileOpen, setFileOpen] = useState(false)
  // File stays open while the right-click menu of a flow (FlowOpMenu, outside this menu) is
  // shown: only an enabled item of it closes File; its label, a greyed item or Esc do not.
  const keepForOpMenu = (e: { target: EventTarget | null; preventDefault: () => void }) => {
    const t = e.target as HTMLElement | null
    if (t?.closest?.('.flow-opmenu') && !t.closest('[role="menuitem"]:not([aria-disabled="true"])')) e.preventDefault()
  }
  const keepOnEscape = (e: KeyboardEvent) => { if (document.querySelector('.flow-opmenu')) e.preventDefault() }
  const scopeTag: Record<FlowScope, string> = {
    shipped: tr('livré', 'shipped'), team: tr('équipe', 'team'), project: tr('projet', 'project'), perso: tr('perso', 'personal'),
  }
  return (
    <div style={{ height: 44, flexShrink: 0, display: 'flex', alignItems: 'center', gap: 6, padding: '0 10px', borderBottom: '1px solid var(--rule)', background: 'var(--paper)' }}>
      <Menu.Root modal={false} open={fileOpen} onOpenChange={setFileOpen}>
        <Menu.Trigger asChild>
          <button type="button" className="flow-tool">{tr('Fichier', 'File')} <ChevronDown size={12} /></button>
        </Menu.Trigger>
        <Menu.Portal>
          <Menu.Content className="flow-menu" align="start" sideOffset={4} collisionPadding={10} onInteractOutside={keepForOpMenu} onEscapeKeyDown={keepOnEscape}>
            <Menu.Item className="flow-menu-item" onSelect={actions.onNew}><FilePlus size={13} /> {tr('Nouveau', 'New')}<span className="shortcut">Ctrl+N</span></Menu.Item>
            <Menu.Sub>
              <Menu.SubTrigger className="flow-menu-item"><FolderOpen size={13} /> {tr('Ouvrir', 'Open')}<ChevronRight size={12} style={{ marginLeft: 'auto' }} /></Menu.SubTrigger>
              <Menu.Portal>
                <Menu.SubContent className="flow-menu" sideOffset={4} collisionPadding={10} style={{ maxHeight: 420, overflowY: 'auto' }}
                                 onInteractOutside={keepForOpMenu} onEscapeKeyDown={keepOnEscape}>
                  {groups.map(g => {
                    // A name shadowed by a narrower scope (perso > project > team > shipped) is not listed.
                    const list = flows.filter(f => f.category === g.key && !f.shadowed)
                    return (
                      <div key={g.key}>
                        <Menu.Label className="flow-menu-label">{g.label}</Menu.Label>
                        {list.length === 0 && <Menu.Item className="flow-menu-item" disabled>{tr('Aucun flow', 'No flow')}</Menu.Item>}
                        {list.map(f => (
                          <Menu.Item key={`${f.scope}:${f.name}`} className="flow-menu-item" onSelect={() => actions.onOpen(f)}
                                     onContextMenu={e => { e.preventDefault(); e.stopPropagation(); actions.onFlowMenu(f, e.clientX, e.clientY) }}>
                            {f.name}
                            {g.key === 'pipe' && f.scope === 'team' && <span className="tag">{tr('équipe', 'team')}</span>}
                            {f.name === current && <span className="shortcut">{tr('ouvert', 'open')}</span>}
                          </Menu.Item>
                        ))}
                      </div>
                    )
                  })}
                </Menu.SubContent>
              </Menu.Portal>
            </Menu.Sub>
            <Menu.Separator className="flow-menu-sep" />
            <Menu.Item className="flow-menu-item" disabled={!!saveBlocked} title={saveBlocked} onSelect={actions.onSave}><Save size={13} /> {tr('Enregistrer', 'Save')}<span className="shortcut">Ctrl+S</span></Menu.Item>
            <Menu.Item className="flow-menu-item" disabled={!current} onSelect={actions.onSaveAs}>{tr('Enregistrer sous…', 'Save as…')}<span className="shortcut">Ctrl+Maj+S</span></Menu.Item>
            <Menu.Item className="flow-menu-item" disabled={!!saveBlocked} title={saveBlocked} onSelect={actions.onIncrement}>{tr('Enregistrer et incrémenter', 'Save and increment')}<span className="shortcut">Alt+Maj+S</span></Menu.Item>
            <Menu.Item className="flow-menu-item" disabled={!current} onSelect={onVersions}><History size={13} /> {tr('Versions…', 'Versions…')}</Menu.Item>
            <Menu.Separator className="flow-menu-sep" />
            {([['duplicate', <Copy size={13} />, tr('Dupliquer…', 'Duplicate…')], ['rename', <Pencil size={13} />, tr('Renommer…', 'Rename…')],
               ['move', <ArrowRightLeft size={13} />, tr('Changer de portée…', 'Change scope…')], ['delete', <Trash2 size={13} />, tr('Supprimer…', 'Delete…')]] as const).map(([op, icon, label]) => {
              const why = current ? actions.manageBlocked(op) : tr('Aucun flow ouvert', 'No open flow')
              return <Menu.Item key={op} className="flow-menu-item" disabled={!!why} title={why ?? undefined} onSelect={() => actions.onManage(op)}>{icon} {label}</Menu.Item>
            })}
            <Menu.Separator className="flow-menu-sep" />
            <Menu.Item className="flow-menu-item" disabled={!canMigrate} title={canMigrate ? undefined : tr('Case Team TD requise', 'Team TD box required')} onSelect={actions.onMigrate}>
              <ArrowUpFromLine size={13} /> {tr('Migrer les actions v1…', 'Migrate v1 actions…')}
            </Menu.Item>
          </Menu.Content>
        </Menu.Portal>
      </Menu.Root>

      {(trail ?? []).map((name, i) => (
        <span key={`${i}:${name}`} style={{ display: 'inline-flex', alignItems: 'center', gap: 4, marginLeft: 4 }}>
          <button type="button" className="flow-tool" onClick={() => onCrumb?.(i)} title={tr('Remonter (U)', 'Go up (U)')}>{name}</button>
          <ChevronRight size={12} color="var(--ink-3)" />
        </span>
      ))}
      <span style={{ fontSize: 12.5, fontWeight: 600, color: 'var(--ink)', marginLeft: 4 }}>{current || '…'}</span>
      {scope && <span className="tag">{scopeTag[scope]}</span>}
      {!!version && <span className="tag" style={{ cursor: 'pointer' }} onClick={onVersions} title={tr('Versions et historique', 'Versions and history')}>v{String(version).padStart(3, '0')}</span>}
      {legacy && <span className="tag">v1</span>}
      {saveBlocked && current && <span className="tag" title={saveBlocked}>{tr('lecture seule', 'read-only')}</span>}
      {problems.errors > 0 && <span className="tag err" title={tr('Enregistrable, mais non activable tant qu\'il reste des erreurs', 'Can be saved, but not activated while errors remain')}>{tr('invalide', 'invalid')}</span>}
      {dirty && !saveBlocked && <span className="tag" title={tr('Ctrl+S pour enregistrer', 'Ctrl+S to save')}>{tr('modifié', 'modified')}</span>}
      {activation?.active && <span className="tag" title={tr('Version lancée par les événements', 'Version started by the events')}>{tr('actif', 'active')} v{String(activation.activeVersion ?? 0).padStart(3, '0')}</span>}
      {activation?.active && activation.current > (activation.activeVersion ?? 0) && (
        <span className="tag" title={tr('L\'ancienne version tourne jusqu\'à la prochaine activation', 'The old version runs until the next activation')}>
          v{String(activation.current).padStart(3, '0')} {tr('non activée', 'not activated')}
        </span>
      )}

      <div style={{ width: 1, height: 20, background: 'var(--rule)', margin: '0 6px' }} />
      {run.running
        ? <button type="button" className="flow-tool" onClick={run.onStop} title={tr('Annuler le run en cours', 'Cancel the running run')}><Square size={13} /> Stop</button>
        : <button type="button" className="flow-tool" disabled={!!run.runBlocked} onClick={run.onRun}
                  title={run.runBlocked ?? tr('Lance le document ouvert (aucune version créée)', 'Runs the open document (no version created)')}>
            <Play size={13} /> Run
          </button>}
      <button type="button" className="flow-tool" disabled={run.running || !!run.dryBlocked} onClick={run.onDry}
              title={run.dryBlocked ?? tr('Essai à blanc du fichier enregistré : rien n\'est écrit, aucun logiciel lancé', 'Dry run of the saved file: nothing written, no software started')}>
        <FlaskConical size={13} /> {tr('Essai', 'Dry run')}
      </button>
      <button type="button" className={`flow-tool${problems.open ? ' on' : ''}`} onClick={problems.onToggle}
              title={problems.state === 'down' ? tr('Vérification indisponible', 'Check unavailable') : tr('Problèmes du flow', 'Flow problems')}>
        {problems.errors > 0 ? <CircleX size={13} color="var(--err)" /> : <TriangleAlert size={13} color={problems.warnings ? 'var(--warn)' : undefined} />}
        {problems.state === 'down' ? '?' : `${problems.errors} / ${problems.warnings}`}
      </button>
      <button type="button" className={`flow-tool${run.runsOpen ? ' on' : ''}`} onClick={run.onToggleRuns} title={tr('Historique des runs', 'Run history')}>
        <ListChecks size={13} /> Runs
      </button>
      {activation && (
        <button type="button" className={`flow-tool${activation.active ? ' on' : ''}`} onClick={activation.onOpen}
                title={tr('Activer : une version figée (Enregistrer et incrémenter), 0 erreur, avertissements lus, essai à blanc réussi', 'Activate: a frozen version (Save and increment), 0 error, warnings read, dry run passed')}>
          <Power size={13} /> {activation.active ? tr('Actif', 'Active') : tr('Activer', 'Activate')}
        </button>
      )}

      <div style={{ width: 1, height: 20, background: 'var(--rule)', margin: '0 6px' }} />
      <button type="button" className="flow-tool" disabled={!!saveBlocked} onClick={onLayout} title={saveBlocked ?? tr('Range le graph de gauche à droite (annulable)', 'Arranges the graph left to right (undoable)')}>
        <LayoutGrid size={13} /> Layout
      </button>
      <button type="button" className="flow-tool" disabled={!!saveBlocked} onClick={onBackdrop} title={saveBlocked ?? tr('Boîte autour des nodes sélectionnés (Ctrl+G)', 'Box around the selected nodes (Ctrl+G)')}><BoxSelect size={13} /> Backdrop</button>
      <button type="button" className="flow-tool" disabled title={tr('Sous-flows : phase P6', 'Sub-flows: phase P6')}><Boxes size={13} /> Subnet</button>
      <button type="button" className="flow-tool" disabled={!!saveBlocked} onClick={onNote} title={saveBlocked ?? tr('Note au centre de la vue (N : à la souris)', 'Note at the view centre (N: at the mouse)')}><StickyNote size={13} /> {tr('Note', 'Sticky note')}</button>

      <div style={{ flex: 1 }} />
      {onBridges && (
        <button type="button" className="flow-tool" onClick={onBridges} title={tr('Bridges d\'extension : logiciels ajoutés sans recompiler FLUX', 'Extension bridges: software added without rebuilding FLUX')}>
          <Plug size={13} /> Bridges
        </button>
      )}
      <button type="button" className={`flow-tool${dots ? ' on' : ''}`} onClick={onToggleDots} title={tr('Points du fond', 'Background dots')}>
        <Grid3x3 size={13} />
      </button>
      <button type="button" className={`flow-tool${straight ? ' on' : ''}`} onClick={onToggleWires} title={tr('Liens droits ou courbes (Maj+S)', 'Straight or curved wires (Shift+S)')}>
        <Spline size={13} /> {straight ? tr('Droits', 'Straight') : tr('Courbes', 'Curved')}
      </button>
      <input
        value={search} onChange={e => onSearch(e.target.value)}
        placeholder={tr('Chercher dans le flow', 'Search in the flow')}
        style={{ fontSize: 12, padding: '4px 8px', background: 'var(--paper-2)', border: '1px solid var(--rule-2)', borderRadius: 5, color: 'var(--ink)', outline: 'none', fontFamily: 'var(--sans)', width: 190 }}
      />
    </div>
  )
}
