// OpenInMenu.tsx — "Importer dans >" for a project file, outside the Folder Manager
// (Production tab: the assembled USD of an asset, the publishes of a task). Same targets as the Folder Manager's context menu: for a USD file,
// what the pipeline loads first (the asset / decor / shot, GET /dcc/load-targets),
// the layer alone second; then every CONNECTED DCC that can import the file.

import { useState } from 'react'
import * as Menu from '@radix-ui/react-dropdown-menu'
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
  const [lt, setLt] = useState<LoadTargets | null>(null)
  const [loading, setLoading] = useState(false)
  const name = relPath.split('/').pop() || relPath
  const isUsd = USD_EXTS.has(fileExt(name))

  const readTargets = (open: boolean) => {
    if (!open || !isUsd) return
    setLoading(true)
    api.getLoadTargets(project, relPath).then(setLt).catch(() => setLt(null)).finally(() => setLoading(false))
  }

  const targets = loading ? [] : importTargets({ project, rel: relPath, dccStatus: dcc, loadTargets: lt })

  return (
    <div style={{ display: 'inline-flex' }} onClick={e => e.stopPropagation()}>
      <Menu.Root modal={false} onOpenChange={readTargets}>
        <Menu.Trigger title={`${text} : ${name}`} disabled={!project || !relPath} style={compact ? _icon : _btn}>
          <ExternalLink size={compact ? 9 : 10} strokeWidth={2} />
          {!compact && <span>{text}</span>}
        </Menu.Trigger>
        <Menu.Portal>
          <Menu.Content className="production-context-menu" align={compact ? 'end' : 'start'} sideOffset={4} collisionPadding={10} style={{ maxWidth: 280 }}>
            {loading && <div style={_hint}>{tr('Lecture…', 'Reading…')}</div>}
            {!loading && targets.length === 0 && (
              <div style={_hint}>
                {tr('Aucun logiciel ouvert ne peut importer ce fichier. Lance-le depuis FLUX puis réessaie.', 'No open software can import this file. Launch it from FLUX then try again.')}
              </div>
            )}
            {!loading && targets.map(t => (
              <Menu.Item key={t.label} className="production-menu-item" onSelect={() => t.run()}>{t.label}</Menu.Item>
            ))}
          </Menu.Content>
        </Menu.Portal>
      </Menu.Root>
    </div>
  )
}

const _hint: React.CSSProperties = { padding: '6px 8px', fontSize: 11, color: 'var(--ink-4)', lineHeight: 1.45 }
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
