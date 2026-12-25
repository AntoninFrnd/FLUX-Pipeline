// UsdComposition — what a published USD file really gives: its prims and the layers it reads (read only).

import { api, type UsdPrimNode } from '../../api/client'
import { Pill, SecTitle } from '../../components/shared/ui'
import { useContractQuery } from '../../hooks/useContracts'
import { useTr } from '../../i18n'

const INDENT = 14
const mono: React.CSSProperties = { fontFamily: 'var(--mono)', fontSize: 11.5 }
const dim: React.CSSProperties = { fontSize: 11, color: 'var(--ink-3)' }

export function UsdComposition({ project, file }: { project: string; file: string }) {
  const { tr } = useTr()
  const composition = useContractQuery(`composition|${project}|${file}`, () => api.getUsdComposition(project, file))

  if (composition.error) return <div style={{ color: 'var(--err)' }}>{composition.error.message}</div>
  if (!composition.data) return <div style={dim}>{tr('Chargement…', 'Loading…')}</div>
  const { tree, layers } = composition.data

  return <div style={{ display: 'flex', flexDirection: 'column', gap: 6, marginTop: 6 }}>
    <div className="card" style={{ padding: '6px 10px' }}>{tree && <Prim node={tree} depth={0} />}</div>
    <SecTitle>{tr('Fichiers lus', 'Files read')}</SecTitle>
    <div className="card" style={{ padding: '6px 10px', display: 'flex', flexDirection: 'column', gap: 2 }}>
      {layers.map(layer => <span key={layer.path} style={{ ...mono, color: layer.root ? 'var(--ink)' : 'var(--ink-3)' }}>{layer.path}</span>)}
    </div>
  </div>
}

function Prim({ node, depth }: { node: UsdPrimNode; depth: number }) {
  return <>
    <div style={{ display: 'flex', alignItems: 'center', gap: 6, paddingLeft: depth * INDENT }}>
      <span style={mono}>{node.name || '/'}</span>
      {node.type && <span style={dim}>{node.type}</span>}
      {node.kind && <Pill>{node.kind}</Pill>}
      {node.purpose && node.purpose !== 'default' && <span style={dim}>{node.purpose}</span>}
      {Object.entries(node.variant_sets).map(([set, { selection }]) => (
        <span key={set} style={{ ...dim, color: 'var(--accent-hi)' }}>{set} = {selection || '-'}</span>
      ))}
      {node.arcs.map(arc => (
        <span key={`${arc.arc}|${arc.asset}|${arc.prim}`} style={dim} title={arc.asset}>{arc.arc} {arc.asset.split('/').pop()}</span>
      ))}
      {node.instanceable && <span style={dim}>instance</span>}
    </div>
    {node.children.map(child => <Prim key={child.path} node={child} depth={depth + 1} />)}
    {node.truncated && !node.instanceable && <div style={{ ...dim, paddingLeft: (depth + 1) * INDENT }}>…</div>}
  </>
}
