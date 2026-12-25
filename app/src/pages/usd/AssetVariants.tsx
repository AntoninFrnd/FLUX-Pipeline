// AssetVariants — the variants an asset offers, and the way to stop offering one. A shot that already
// picked a retired variant still loads it.

import { useState } from 'react'
import { toast } from 'sonner'
import { listVariants, retireVariant, type AssetVariant } from '../../api/usdAssembly'
import { Btn, SecTitle } from '../../components/shared/ui'
import { useContractQuery } from '../../hooks/useContracts'
import { useTr } from '../../i18n'
import { refId, type EntityRef } from '../../lib/contracts'

export function AssetVariants({ asset }: { asset: EntityRef }) {
  const { tr } = useTr()
  const [busy, setBusy] = useState(false)
  const variants = useContractQuery(`variants|${asset.project}|${refId(asset)}`, () => listVariants(asset))

  if (variants.error) return <div style={{ color: 'var(--err)' }}>{variants.error.message}</div>
  if (!variants.data?.length) return null

  const change = async (variant: AssetVariant, retired: boolean) => {
    setBusy(true)
    try {
      await retireVariant(asset, variant, retired)
      window.dispatchEvent(new Event('flux:refresh'))
    } catch (e) {
      toast.error((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return <>
    <SecTitle>{tr('Variantes', 'Variants')}</SecTitle>
    {variants.data.map(variant => (
      <div key={`${variant.set}|${variant.name}`} style={{ display: 'flex', alignItems: 'center', gap: 8, minHeight: 26 }}>
        <span style={{ color: 'var(--ink-3)', minWidth: 90 }}>{variant.set}</span>
        <span style={{ minWidth: 120, color: variant.retired ? 'var(--ink-3)' : 'var(--ink)' }}>{variant.name}</span>
        {variant.is_default && <span style={{ color: 'var(--ink-3)' }}>{tr('par défaut', 'default')}</span>}
        {!variant.is_default && !variant.retired && (
          <Btn sm ghost disabled={busy}
            title={tr('Ne plus la proposer ; les plans qui l’ont déjà la gardent', 'Stop offering it; the shots that have it keep it')}
            onClick={() => void change(variant, true)}>{tr('Retirer', 'Retire')}</Btn>
        )}
        {variant.retired && <span style={{ color: 'var(--warn)' }}>{tr('retirée', 'retired')}</span>}
        {variant.retired === 'flux' && (
          <Btn sm ghost disabled={busy} onClick={() => void change(variant, false)}>{tr('Remettre', 'Offer again')}</Btn>
        )}
      </div>
    ))}
  </>
}
