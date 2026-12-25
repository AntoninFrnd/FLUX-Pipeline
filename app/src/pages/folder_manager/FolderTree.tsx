// Left column of the Folder Manager: the folders of every project, to go from one to another in a click.
// Files stay in the views; a folder is read on disk only when it is unfolded.
import { useEffect, useState } from 'react'
import { ChevronDown, ChevronRight } from 'lucide-react'
import { api } from '../../api/client'
import { useSessionState } from '../../hooks/useSessionState'
import { useTr } from '../../i18n'
import { allowFileDrop, droppedItems } from '../../lib/droppedFiles'
import { moveTreeFocus } from '../../lib/treeKeys'
import { useFolderManager, type NavLevel } from './shared'

interface TreeProps {
  nav: NavLevel
  onOpen: (level: NavLevel) => void
}

interface BranchProps extends TreeProps {
  project: string
  subpath: string[]
  depth: number
  unfolded: string[]
  onFold: (path: string, open: boolean) => void
}

export function FolderTree({ projects, nav, onOpen }: TreeProps & { projects: string[] }) {
  const { tr } = useTr()
  const [unfolded, setUnfolded] = useSessionState<string[]>('fm.tree.unfolded', [])

  // The folder shown in the active view is always visible in the tree.
  const openPath = nav.kind === 'inside' ? pathOf(nav.project, nav.subpath) : ''
  useEffect(() => {
    if (!openPath) return
    const parents = parentPaths(openPath)
    setUnfolded(prev => [...new Set([...prev, ...parents])])
  }, [openPath, setUnfolded])

  const fold = (path: string, open: boolean) =>
    setUnfolded(prev => (open ? [...prev, path] : prev.filter(p => p !== path)))

  return (
    <nav className="folder-tree" aria-label={tr('Dossiers', 'Folders')} onKeyDown={moveTreeFocus}>
      {projects.map(project => (
        <Branch key={project} project={project} subpath={[]} depth={0} nav={nav} onOpen={onOpen}
          unfolded={unfolded} onFold={fold} />
      ))}
    </nav>
  )
}

/** One folder and, once unfolded, the folders inside it. */
function Branch({ project, subpath, depth, nav, onOpen, unfolded, onFold }: BranchProps) {
  const { tr } = useTr()
  const drop = useFolderDrop(project, subpath)
  const path = pathOf(project, subpath)
  const open = unfolded.includes(path)
  const active = nav.kind === 'inside' && pathOf(nav.project, nav.subpath) === path
  const name = subpath.at(-1) ?? project
  const folders = useFolders(project, subpath.join('/'), open)

  const show = () => {
    if (!open) onFold(path, true)
    onOpen({ kind: 'inside', project, subpath })
  }

  return (
    <div role="group" aria-label={name}>
      <div className="folder-row" style={{ paddingLeft: depth * 12 }}>
        <button className="folder-fold" tabIndex={-1} aria-label={open ? tr('Replier', 'Fold') : tr('Déplier', 'Unfold')}
          onClick={() => onFold(path, !open)}>
          {open ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
        </button>
        <button className={rowClass(active, drop.over)} aria-expanded={open} aria-current={active || undefined} title={name}
          onClick={show} {...drop.handlers}>
          <span>{name}</span>
        </button>
      </div>
      {open && folders.map(folder => (
        <Branch key={folder} project={project} subpath={[...subpath, folder]} depth={depth + 1}
          nav={nav} onOpen={onOpen} unfolded={unfolded} onFold={onFold} />
      ))}
    </div>
  )
}

/** Names of the folders inside a folder, read again after each write on disk. */
function useFolders(project: string, subpath: string, open: boolean): string[] {
  const { fsTick, showSetup } = useFolderManager()
  const [folders, setFolders] = useState<string[]>([])

  useEffect(() => {
    if (!open) return
    let current = true
    api.browseProject(project, subpath || undefined, showSetup)
      .then(found => { if (current) setFolders(found.folders.map(f => f.name)) })
      .catch(() => { if (current) setFolders([]) })   // deleted since: the view says why
    return () => { current = false }
  }, [project, subpath, open, fsTick, showSetup])

  return folders
}

/** Items dropped on a row go into its folder, as they do on a folder of the views. */
function useFolderDrop(project: string, subpath: string[]) {
  const fm = useFolderManager()
  const [over, setOver] = useState(false)

  const onDragOver = (e: React.DragEvent) => {
    if (allowFileDrop(e)) fm.dragRef.current = null   // left by a drag whose view closed before its end
    else if (!fm.dragRef.current) return
    e.preventDefault()
    setOver(true)
  }

  const onDrop = (e: React.DragEvent) => {
    e.preventDefault()
    setOver(false)
    const dragged = fm.dragRef.current
    fm.dragRef.current = null

    const dest = { project, subpath }
    if (!dragged) { void fm.bringIn(droppedItems(e), dest); return }

    const target = pathOf(project, subpath)
    const source = pathOf(dragged.project, dragged.subpath)
    const names = dragged.names.filter(name => !isInside(target, `${source}/${name}`))
    if (target === source || names.length === 0) return
    void fm.transfer({ ...dragged, names }, dest, e.ctrlKey ? 'copy' : 'move')
  }

  return { over, handlers: { onDragOver, onDragLeave: () => setOver(false), onDrop } }
}

function pathOf(project: string, subpath: string[]): string {
  return [project, ...subpath].join('/')
}

function parentPaths(path: string): string[] {
  const parts = path.split('/')
  return parts.slice(1).map((_, i) => parts.slice(0, i + 1).join('/'))
}

function isInside(path: string, folder: string): boolean {
  return path === folder || path.startsWith(`${folder}/`)
}

function rowClass(active: boolean, over: boolean): string {
  if (over) return 'tree-row drop'
  return active ? 'tree-row active' : 'tree-row'
}
