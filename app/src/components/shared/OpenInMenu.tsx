// OpenInMenu.tsx — "Importer dans >" for a project file, outside the Folder Manager
// (Production tab: the assembled USD of an asset, the publishes of a task; the maintainer
// 2026-09-26). Same targets as the Folder Manager's context menu: for a USD file,
// what the pipeline loads first (the asset / decor / shot, GET /dcc/load-targets),
// the layer alone second; then every CONNECTED DCC that can import the file.

import { useEffect, useRef, useState } from 'react'
import { ExternalLink } from 'lucide-react'
import { api } from '../../api/client'
import type { LoadTargets } from '../../api/client'
import { useDccStatus } from '../../hooks/useDccStatus'
import { fileExt, importTargets } from '../../pages/folder_manager/open_in'
import { USD_EXTS } from '../../pages/folder_manager/shared'
import { useTr } from '../../i18n'

/** Project-relative path of a stored path ("$FLUX/DOSSIER_PROJETS/<project>/..." or absolute). */
export function projectRelPath(project: string, stored: string): string {
  const p = (stored || '').replace(/\\/g, '/')
  const marker = `/${project}/`
  const i = p.indexOf(marker)
  return i >= 0 ? p.slice(i + marker.length) : p.replace(/^\/+/, '')
}

export function OpenInMenu({ project, relPath, label, compact = false }: {
  project: string
  relPath: string            // project-relative file path
  label?: string
  compact?: boolean          // icon-only button (publish rows)
}) {
  const { tr } = useTr()
  const text = label ?? tr('Importer dans', 'Import into')
  const dcc = useDccStatus()
  const [open, setOpen] = useState(false)
  const [lt, setLt] = useState<LoadTargets | null>(null)
  const [loading, setLoading] = useState(false)
  const ref = useRef<HTMLDivElement>(null)
  const name = relPath.split('/').pop() || relPath
  const isUsd = USD_EXTS.has(fileExt(name))

  useEffect(() => {
    if (!open) return
    const h = (e: MouseEvent) => { if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false) }
    document.addEventListener('mousedown', h)
    return () => document.removeEventListener('mousedown', h)
  }, [open])

  const toggle = (e: React.MouseEvent) => {
    e.stopPropagation()
    const next = !open
    setOpen(next)
    if (next && isUsd && project && relPath) {
      setLoading(true)
      api.getLoadTargets(project, relPath).then(setLt).catch(() => setLt(null)).finally(() => setLoading(false))
    }
  }

  const targets = loading ? [] : importTargets({ project, rel: relPath, dccStatus: dcc, loadTargets: lt })

  return (
    <div ref={ref} style={{ position: 'relative', display: 'inline-flex' }} onClick={e => e.stopPropagation()}>
      <button onClick={toggle} title={`${text} : ${name}`} disabled={!project || !relPath} style={compact ? _icon : _btn}>
        <ExternalLink size={compact ? 9 : 10} strokeWidth={2} />
        {!compact && <span>{text}</span>}
      </button>
      {open && (
        <div style={{
          position: 'absolute', top: 'calc(100% + 4px)', [compact ? 'right' : 'left']: 0, zIndex: 700, minWidth: 220,
          padding: 4, borderRadius: 7, border: '1px solid var(--rule-2)', background: 'var(--paper)',
          boxShadow: 'var(--shadow-md)', fontFamily: 'var(--sans)',
        }}>
          {loading && <div style={{ padding: '6px 8px', fontSize: 11, color: 'var(--ink-4)' }}>{tr('Lecture…', 'Reading…')}</div>}
          {!loading && targets.length === 0 && (
            <div style={{ padding: '6px 8px', fontSize: 11, color: 'var(--ink-4)', lineHeight: 1.45 }}>
              {tr('Aucun logiciel ouvert ne peut importer ce fichier. Lance-le depuis FLUX puis réessaie.', 'No open software can import this file. Launch it from FLUX then try again.')}
            </div>
          )}
          {!loading && targets.map(t => (
            <div key={t.label} onClick={() => { setOpen(false); t.run() }}
              style={{ padding: '6px 8px', borderRadius: 5, fontSize: 11, color: 'var(--ink-2)', cursor: 'pointer' }}
              onMouseEnter={e => { e.currentTarget.style.background = 'var(--accent-soft)' }}
              onMouseLeave={e => { e.currentTarget.style.background = 'transparent' }}>
              {t.label}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

const _btn: React.CSSProperties = {
  display: 'inline-flex', alignItems: 'center', gap: 4, padding: '4px 10px', borderRadius: 6,
  border: '1px solid var(--rule-2)', background: 'var(--paper)', color: 'var(--ink-2)',
  fontFamily: 'var(--sans)', fontSize: 11, cursor: 'pointer',
}
const _icon: React.CSSProperties = {
  display: 'inline-flex', alignItems: 'center', justifyContent: 'center', width: 18, height: 18,
  borderRadius: 4, border: '1px solid var(--rule-2)', background: 'var(--paper-2)', color: 'var(--ink-3)',
  cursor: 'pointer', padding: 0,
}
