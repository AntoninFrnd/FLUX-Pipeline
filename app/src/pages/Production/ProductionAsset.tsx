// ProductionAsset — root shows big category tiles (Chara / Enviro /
// Props). Click a tile → drilldown view listing just that category's
// assets, with a back button. Clicking empty background deselects.

import { useMemo } from 'react'
import { ChevronLeft } from 'lucide-react'
import type { ProductionAsset as Asset, ProductionAssetGroup, ProductionState } from '../../types'
import { TYPE_ORDER } from './util'
import { useProfile } from '../../hooks/useProfile'
import { useProject } from '../../ProjectContext'
import { CategoryTile, ProdBtn } from './ProdButtons'
import type { Selection } from './Production'
import { useTr } from '../../i18n'

interface Props {
  state:        ProductionState
  setState:     (patch: (prev: ProductionState) => ProductionState) => void
  selection:    Selection
  setSelection: (s: Selection) => void
  activeCategory:    string | null
  setActiveCategory: (c: string | null) => void
  onAssetClicked?:   () => void
}

export function ProductionAsset({
  state, setState, selection, setSelection,
  activeCategory, setActiveCategory, onAssetClicked,
}: Props) {
  const { tr } = useTr()
  const profile = useProfile(useProject().project)

  // Bucket assets by class + counts for the root tiles.
  const countByClass = useMemo(() => {
    const m: Record<string, number> = {}
    for (const cls of TYPE_ORDER) m[cls] = 0
    for (const a of state.assets) {
      const c = a.type
      m[c] = (m[c] ?? 0) + 1
    }
    return m
  }, [state.assets])

  const deselectOnBackground: React.MouseEventHandler<HTMLDivElement> = (e) => {
    if (e.target === e.currentTarget) setSelection({ kind: 'none' })
  }

  // ── Root : tiles ──────────────────────────────────────────────────────────
  if (!activeCategory) {
    return (
      <div
        onClick={deselectOnBackground}
        style={{ padding: '24px 20px', minHeight: '100%' }}
      >
        <div style={{
          display: 'flex', flexWrap: 'wrap', gap: 14,
        }}>
          {TYPE_ORDER.map(cls => (
            <CategoryTile
              key={cls}
              label={profile.plural('type', cls)}
              count={countByClass[cls] ?? 0}
              color={profile.color('type', cls)}
              onClick={() => { setActiveCategory(cls); setSelection({ kind: 'none' }) }}
            />
          ))}
        </div>
      </div>
    )
  }

  // ── Drilldown : one category ────────────────────────────────────────────────
  return (
    <div
      onClick={deselectOnBackground}
      style={{ padding: '16px 20px', minHeight: '100%', display: 'flex', flexDirection: 'column', gap: 16 }}
    >
      <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
        <ProdBtn
          variant="ghost"
          size="sm"
          onClick={() => { setActiveCategory(null); setSelection({ kind: 'none' }) }}
        >
          <ChevronLeft size={11} strokeWidth={2} /> {tr('Retour', 'Back')}
        </ProdBtn>
        <div style={{
          display: 'flex', alignItems: 'center', gap: 8,
          fontFamily: 'var(--sans)', fontSize: 14, fontWeight: 600, color: 'var(--ink)',
        }}>
          <span style={{
            width: 9, height: 9, borderRadius: '50%',
            background: profile.color('type', activeCategory), boxShadow: `0 0 6px ${profile.color('type', activeCategory)}`,
          }} />
          {profile.plural('type', activeCategory)}
        </div>
      </div>

      <CategoryContent
        cls={activeCategory}
        state={state}
        setState={setState}
        selection={selection}
        setSelection={setSelection}
        onAssetClicked={onAssetClicked}
      />
    </div>
  )
}

// ── contents of one category ────────────────────────────────────────────────
function CategoryContent({ cls, state, setState, selection, setSelection, onAssetClicked }: {
  cls:            string
  state:          ProductionState
  setState:       (patch: (prev: ProductionState) => ProductionState) => void
  selection:      Selection
  setSelection:   (s: Selection) => void
  onAssetClicked?: () => void
}) {
  const { tr } = useTr()
  const profile = useProfile(useProject().project)
  const color = profile.color('type', cls)

  const groups = useMemo(
    () => state.asset_groups.filter(g => g.type === cls).sort((a, b) => a.order - b.order),
    [state.asset_groups, cls],
  )
  const assets = useMemo(
    () => state.assets.filter(a => a.type === cls).sort((a, b) => a.order - b.order),
    [state.assets, cls],
  )
  const loose = assets.filter(a => !a.group_id)

  const empty = groups.length === 0 && loose.length === 0

  const onDropAsset = (draggedId: string, targetIdx: number, groupId: string | null) => {
    setState(prev => {
      const list = prev.assets.map(a => ({ ...a }))
      const src = list.find(a => a.id === draggedId)
      if (!src) return prev
      src.type    = cls
      src.group_id = groupId
      const bucket = list
        .filter(a => a.type === cls && a.group_id === groupId && a.id !== draggedId)
        .sort((x, y) => x.order - y.order)
      bucket.splice(Math.max(0, Math.min(targetIdx, bucket.length)), 0, src)
      const orderMap = new Map(bucket.map((a, i) => [a.id, i]))
      return { ...prev, assets: list.map(a => (orderMap.has(a.id) ? { ...a, order: orderMap.get(a.id)! } : a)) }
    })
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
      {empty && (
        <div style={{ padding: '20px 4px', fontSize: 11, color: 'var(--ink-4)' }}>
          {tr('Aucun asset ici. Utilise le menu Edit pour en créer.', 'No asset here. Use the Edit menu to create some.')}
        </div>
      )}

      {groups.map(g => (
        <GroupBox
          key={g.id}
          group={g}
          assets={assets.filter(a => a.group_id === g.id)}
          color={color}
          selection={selection}
          onSelect={setSelection}
          onAssetClicked={onAssetClicked}
          onDrop={(id, i) => onDropAsset(id, i, g.id)}
        />
      ))}

      <ChipRow
        color={color}
        assets={loose}
        selection={selection}
        onSelect={setSelection}
        onAssetClicked={onAssetClicked}
        onDrop={(id, i) => onDropAsset(id, i, null)}
      />
    </div>
  )
}

// ── group box ────────────────────────────────────────────────────────────────
function GroupBox({ group, assets, color, selection, onSelect, onAssetClicked, onDrop }: {
  group:          ProductionAssetGroup
  assets:         Asset[]
  color:          string
  selection:      Selection
  onSelect:       (s: Selection) => void
  onAssetClicked?: () => void
  onDrop:         (draggedId: string, targetIdx: number) => void
}) {
  const active = selection.kind === 'group' && selection.id === group.id
  return (
    <div
      onClick={(e) => { e.stopPropagation(); onSelect({ kind: 'group', id: group.id }) }}
      style={{
        border: `1px solid ${active ? 'var(--rule-3)' : 'var(--rule-2)'}`,
        borderRadius: 10, padding: '10px 12px',
        background: active ? 'var(--accent-soft)' : 'var(--paper-2)',
        boxShadow: 'var(--shadow-xs)',
      }}
    >
      <div style={{
        display: 'flex', alignItems: 'center', gap: 8, marginBottom: 8,
        fontFamily: 'var(--mono)', fontSize: 11, letterSpacing: '0.08em', color: 'var(--ink-2)',
      }}>
        <span style={{ width: 6, height: 6, borderRadius: 3, background: color }} />
        <span style={{ textTransform: 'uppercase' }}>{group.name}</span>
      </div>
      <ChipRow color={color} assets={assets} selection={selection} onSelect={onSelect} onAssetClicked={onAssetClicked} onDrop={onDrop} />
    </div>
  )
}

// ── chip row ────────────────────────────────────────────────────────────────
function ChipRow({ color, assets, selection, onSelect, onAssetClicked, onDrop }: {
  color:          string
  assets:         Asset[]
  selection:      Selection
  onSelect:       (s: Selection) => void
  onAssetClicked?: () => void
  onDrop:         (draggedId: string, targetIdx: number) => void
}) {
  return (
    <div
      onDragOver={e => { e.preventDefault(); e.dataTransfer.dropEffect = 'move' }}
      onDrop={e => {
        e.preventDefault()
        const id = e.dataTransfer.getData('text/flux-asset-id')
        if (!id) return
        onDrop(id, assets.length)
      }}
      style={{ display: 'flex', flexWrap: 'wrap', gap: 8, minHeight: 42 }}
    >
      {assets.map((a, i) => (
        <Chip
          key={a.id}
          asset={a}
          color={color}
          active={selection.kind === 'asset' && selection.id === a.id}
          onClick={() => { onSelect({ kind: 'asset', id: a.id }); onAssetClicked?.() }}
          onDragStart={e => {
            e.dataTransfer.effectAllowed = 'move'
            e.dataTransfer.setData('text/flux-asset-id', a.id)
          }}
          onDropBefore={id => onDrop(id, i)}
        />
      ))}
    </div>
  )
}

// ── chip (big, rounded, solid-coloured) ─────────────────────────────────────
function Chip({ asset, color, active, onClick, onDragStart, onDropBefore }: {
  asset:        Asset
  color:        string
  active:       boolean
  onClick:      () => void
  onDragStart:  React.DragEventHandler
  onDropBefore: (draggedId: string) => void
}) {
  return (
    <div
      draggable
      onDragStart={onDragStart}
      onDragOver={e => { e.preventDefault(); e.dataTransfer.dropEffect = 'move' }}
      onDrop={e => {
        e.preventDefault(); e.stopPropagation()
        const id = e.dataTransfer.getData('text/flux-asset-id')
        if (id && id !== asset.id) onDropBefore(id)
      }}
      onClick={(e) => { e.stopPropagation(); onClick() }}
      style={{
        display: 'inline-flex', alignItems: 'center', gap: 8,
        padding: '9px 16px', borderRadius: 10,
        border: `1px solid ${active ? 'var(--rule-3)' : color}`,
        outline: active ? '2px solid var(--accent-soft)' : 'none',
        background: color,
        color: 'var(--paper)',
        fontSize: 12, fontWeight: 600, fontFamily: 'var(--sans)',
        cursor: 'pointer',
        boxShadow: '0 2px 6px rgba(0,0,0,0.35), inset 0 1px 0 rgba(255,255,255,0.15)',
        transition: 'transform 0.14s, filter 0.14s',
      }}
      onMouseEnter={e => (e.currentTarget.style.transform = 'scale(1.04)')}
      onMouseLeave={e => (e.currentTarget.style.transform = 'scale(1)')}
    >
      <span style={{ fontFamily: 'var(--mono)', fontSize: 11, letterSpacing: '0.05em' }}>{asset.name}</span>
    </div>
  )
}
