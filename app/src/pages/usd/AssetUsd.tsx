// AssetUsd — under the assembly of an asset: the copies of a decor, edited in place, or the decors
// that hold the asset. What the assembled file really contains is folded under "Advanced".

import { useCallback, useEffect, useState } from 'react'
import { toast } from 'sonner'
import { api, type UsdAssetInfo, type UsdLibrary } from '../../api/client'
import { Btn, Pill, SecTitle } from '../../components/shared/ui'
import { useTr } from '../../i18n'
import type { EntityRef } from '../../lib/contracts'
import { AssetVariants } from './AssetVariants'
import { DecorEditor } from './DecorEditor'
import { UsdComposition } from './UsdComposition'

const DECOR_TYPE = 'set'

interface Usd { library: UsdLibrary; asset: UsdAssetInfo }

export function AssetUsd({ entity, onOpenAsset }: { entity: EntityRef; onOpenAsset?: (name: string) => void }) {
  const { tr } = useTr()
  const { project, name } = entity
  const [usd, setUsd] = useState<Usd | null>(null)
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    try {
      const [library, asset] = await Promise.all([api.getUsdLibrary(project), api.getUsdAsset(project, name)])
      setUsd({ library, asset })
      setError('')
    } catch (e) {
      setError((e as Error).message)
    }
  }, [project, name])

  useEffect(() => {
    const reload = () => { void load() }
    reload()
    window.addEventListener('flux:refresh', reload)
    return () => window.removeEventListener('flux:refresh', reload)
  }, [load])

  if (error) return <div style={{ color: 'var(--err)' }}>{error}</div>
  if (!usd) return null

  const { library, asset } = usd
  const decor = library.assemblies.find(assembly => assembly.name === name)
  const file = decor?.file ?? asset.component?.live

  // The table above reads the same files: it reloads with this one.
  const changed = () => { window.dispatchEvent(new Event('flux:refresh')) }

  return <>
    {decor && <DecorEditor project={project} decor={decor} assets={library.components} onOpenAsset={onOpenAsset} onChanged={changed} />}
    {!decor && asset.type === DECOR_TYPE && (
      <NewDecor project={project} name={name} decors={library.assemblies.map(assembly => assembly.name)} onCreated={changed} />
    )}
    {asset.used_by.length > 0 && <>
      <SecTitle>{tr('Utilisé dans', 'Used in')}</SecTitle>
      <div style={{ display: 'flex', gap: 4, flexWrap: 'wrap' }}>
        {asset.used_by.map(user => (
          <Pill key={user} onClick={onOpenAsset && (() => onOpenAsset(user))} style={{ cursor: onOpenAsset ? 'pointer' : undefined }}>{user}</Pill>
        ))}
      </div>
    </>}
    {file && <Advanced project={project} file={file} asset={asset.component ? entity : null} />}
  </>
}

/** Starts a decor: empty, or with the copies of another one. */
function NewDecor({ project, name, decors, onCreated }: {
  project: string; name: string; decors: string[]; onCreated: () => void
}) {
  const { tr } = useTr()
  const [source, setSource] = useState('')
  const [busy, setBusy] = useState(false)

  const create = async () => {
    setBusy(true)
    try {
      const result = await api.createUsdAssembly(project, name, source || undefined)
      result.warnings.forEach(warning => toast.warning(warning))
      onCreated()
    } catch (e) {
      toast.error((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
    {decors.length > 0 && (
      <select className="usd-field" value={source} onChange={e => setSource(e.target.value)}>
        <option value="">{tr('Décor vide', 'Empty decor')}</option>
        {decors.map(decor => <option key={decor} value={decor}>{tr(`Copie de ${decor}`, `Copy of ${decor}`)}</option>)}
      </select>
    )}
    <Btn sm primary disabled={busy} onClick={() => void create()}>{tr('Composer ce décor', 'Compose this decor')}</Btn>
  </div>
}

function Advanced({ project, file, asset }: { project: string; file: string; asset: EntityRef | null }) {
  const { tr } = useTr()
  const [open, setOpen] = useState(false)
  return <details onToggle={e => setOpen(e.currentTarget.open)}>
    <summary style={{ cursor: 'pointer', color: 'var(--ink-3)' }}>{tr('Avancé', 'Advanced')}</summary>
    {open && asset && <AssetVariants asset={asset} />}
    {open && <UsdComposition project={project} file={file} />}
  </details>
}
