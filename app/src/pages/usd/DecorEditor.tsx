// DecorEditor — the copies of assets that make a decor: add, change, rename, duplicate, remove, choose a
// variant, and take their positions from the scene open in Maya or Houdini. Each change is saved at once.

import { useState } from 'react'
import { CopyPlus, ExternalLink, Trash2 } from 'lucide-react'
import { toast } from 'sonner'
import {
  api, type UsdAssemblyInfo, type UsdAssemblyInstance, type UsdAssemblyOp, type UsdComponentInfo,
} from '../../api/client'
import { Btn, SecTitle } from '../../components/shared/ui'
import { useTr } from '../../i18n'

const PRIM_NAME = /^[A-Za-z_][A-Za-z0-9_]*$/
const MAX_COPIES = 500

interface Props {
  project:      string
  decor:        UsdAssemblyInfo
  assets:       UsdComponentInfo[]
  onOpenAsset?: (name: string) => void
  onChanged:    () => void
}

export function DecorEditor({ project, decor, assets, onOpenAsset, onChanged }: Props) {
  const { tr } = useTr()
  const [busy, setBusy] = useState(false)

  const run = async (change: () => Promise<{ warnings: string[] }>) => {
    setBusy(true)
    try {
      const result = await change()
      result.warnings.forEach(warning => toast.warning(warning))
      onChanged()
    } catch (e) {
      toast.error((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  const edit = (operation: UsdAssemblyOp) => void run(() => api.editUsdAssembly(project, decor.name, [operation]))
  const placeFrom = (software: 'maya' | 'houdini') => void run(() => api.publishUsdLayout(project, decor.name, software))

  return <>
    <SecTitle>{tr('Assets du décor', 'Assets of the decor')}</SecTitle>
    {decor.instances.length === 0 && <div style={{ color: 'var(--ink-3)' }}>{tr('Décor vide : ajoute un premier asset.', 'Empty decor: add a first asset.')}</div>}
    {decor.instances.map(copy => (
      <CopyRow key={copy.prim} copy={copy} assets={assets} busy={busy} onEdit={edit} onOpenAsset={onOpenAsset} />
    ))}
    <AddCopies assets={assets} busy={busy} onAdd={(asset, count) => edit({ op: 'add', asset, count })} />

    {decor.instances.length > 0 && <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
      <span style={{ flex: 1, color: 'var(--ink-3)' }} title={decor.layout ?? undefined}>
        {decor.layout_version
          ? tr(`Positions : ${decor.layout_version}`, `Positions: ${decor.layout_version}`)
          : tr('Positions : pas encore données', 'Positions: not given yet')}
      </span>
      <span style={{ color: 'var(--ink-3)' }}>{tr('Reprendre celles de la scène ouverte dans', 'Take those of the scene open in')}</span>
      <Btn sm ghost disabled={busy} title={tr('Le groupe du décor importé', 'The group of the imported decor')}
        onClick={() => placeFrom('maya')}>Maya</Btn>
      <Btn sm ghost disabled={busy} title={tr('Le node LOP sélectionné, sinon /stage', 'The selected LOP node, else /stage')}
        onClick={() => placeFrom('houdini')}>Houdini</Btn>
    </div>}
  </>
}

function CopyRow({ copy, assets, busy, onEdit, onOpenAsset }: {
  copy: UsdAssemblyInstance; assets: UsdComponentInfo[]; busy: boolean
  onEdit: (operation: UsdAssemblyOp) => void; onOpenAsset?: (name: string) => void
}) {
  const { tr } = useTr()
  const name = copy.prim.split('/').pop() ?? copy.prim
  const asset = assets.find(one => one.name === copy.component)
  const variantSets = Object.entries(asset?.variant_sets ?? {})

  const rename = (field: HTMLInputElement) => {
    const wanted = field.value.trim()
    if (wanted === name) return
    if (PRIM_NAME.test(wanted)) {
      onEdit({ op: 'rename', name, new_name: wanted })
      return
    }
    toast.error(tr('Lettres, chiffres et _ seulement, sans commencer par un chiffre.', 'Letters, digits and _ only, not starting with a digit.'))
    field.value = name
  }

  return <div className="card" style={{ display: 'flex', alignItems: 'center', gap: 6, padding: '4px 8px', borderColor: copy.broken ? 'var(--warn)' : undefined }}>
    <input className="usd-field" style={{ flex: 1, minWidth: 80 }} defaultValue={name} disabled={busy} aria-label={tr('Nom', 'Name')}
      onBlur={e => rename(e.currentTarget)} onKeyDown={e => { if (e.key === 'Enter') e.currentTarget.blur() }} />
    <select className="usd-field" value={copy.component} disabled={busy} aria-label="Asset"
      onChange={e => onEdit({ op: 'relink', name, asset: e.target.value })}>
      {!asset && <option value={copy.component}>{copy.component}</option>}
      {assets.map(one => <option key={one.name} value={one.name}>{one.name}</option>)}
    </select>
    {variantSets.map(([set, variants]) => (
      <select key={set} className="usd-field" value={copy.choices[set] ?? ''} disabled={busy} aria-label={set}
        onChange={e => onEdit({ op: 'set_choice', name, set, choice: e.target.value })}>
        <option value="">{tr(`${set} : comme l’asset`, `${set}: as the asset`)}</option>
        {variants.map(variant => <option key={variant} value={variant}>{variant}</option>)}
        {copy.choices[set] && !variants.includes(copy.choices[set]) && (
          <option value={copy.choices[set]}>{tr(`${copy.choices[set]} (retirée)`, `${copy.choices[set]} (retired)`)}</option>
        )}
      </select>
    ))}
    {copy.broken && <span style={{ color: 'var(--warn)' }}>{tr('pas encore publié', 'not published yet')}</span>}
    {onOpenAsset && <Btn sm ghost title={tr('Ouvrir l’asset', 'Open the asset')} onClick={() => onOpenAsset(copy.component)}><ExternalLink size={11} /></Btn>}
    <Btn sm ghost disabled={busy} title={tr('Dupliquer', 'Duplicate')} onClick={() => onEdit({ op: 'duplicate', name })}><CopyPlus size={11} /></Btn>
    <Btn sm ghost disabled={busy} title={tr('Retirer', 'Remove')} onClick={() => onEdit({ op: 'remove', name })}><Trash2 size={11} /></Btn>
  </div>
}

function AddCopies({ assets, busy, onAdd }: {
  assets: UsdComponentInfo[]; busy: boolean; onAdd: (asset: string, count: number) => void
}) {
  const { tr } = useTr()
  const [asset, setAsset] = useState('')
  const [count, setCount] = useState(1)

  if (!assets.length) return <div style={{ color: 'var(--ink-3)' }}>{tr('Publie d’abord un asset en USD.', 'Publish an asset as USD first.')}</div>
  return <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
    <select className="usd-field" value={asset} onChange={e => setAsset(e.target.value)} aria-label="Asset">
      <option value="">{tr('Choisir un asset', 'Pick an asset')}</option>
      {assets.map(one => <option key={one.name} value={one.name}>{one.name}</option>)}
    </select>
    <input className="usd-field" style={{ width: 52 }} type="number" min={1} max={MAX_COPIES} value={count} aria-label={tr('Nombre', 'Count')}
      onChange={e => setCount(Math.min(MAX_COPIES, Math.max(1, Number(e.target.value))))} />
    <Btn sm primary disabled={busy || !asset} onClick={() => onAdd(asset, count)}>{tr('Ajouter', 'Add')}</Btn>
  </div>
}
