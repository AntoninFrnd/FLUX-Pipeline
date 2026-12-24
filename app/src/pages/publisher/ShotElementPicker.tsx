// The characters and props of a shot: the artist ticks the ones to publish, one USD animation each.

import { RefreshCw } from 'lucide-react'
import { Btn, SecTitle } from '../../components/shared/ui'
import { useTr } from '../../i18n'
import type { PickableElement } from '../../lib/shotElements'
import type { ShotElements } from './useShotElements'

export function ShotElementPicker({ list }: { list: ShotElements }) {
  const { tr } = useTr()
  const { elements, ticked, isLoading, error } = list

  let summary = tr(`${ticked.length} / ${elements.length} coché(s) · un fichier par élément`,
                   `${ticked.length} / ${elements.length} ticked · one file per element`)
  if (error) summary = error
  else if (elements.length === 0) {
    summary = tr("Aucun élément : complète le casting du plan (Production) et publie l'asset",
                 'No element: fill in the casting of the shot (Production) and publish the asset')
  }

  return (
    <div style={{ padding: '0 20px 12px', flexShrink: 0 }}>
      <SecTitle>{tr('ÉLÉMENTS DU PLAN', 'SHOT ELEMENTS')}</SecTitle>
      <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: elements.length ? 8 : 0 }}>
        <Btn ghost disabled={isLoading} style={{ height: 26, gap: 5, flexShrink: 0 }} onClick={() => { void list.reload() }}>
          <RefreshCw size={11} strokeWidth={2} />
          {isLoading ? tr('Lecture…', 'Reading…') : tr('Relire', 'Reload')}
        </Btn>
        <div style={{ fontSize: 11, color: 'var(--ink-4)', minWidth: 0 }}>{isLoading ? '' : summary}</div>
      </div>
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
        {elements.map(element => (
          <ElementChip key={element.name} element={element} isTicked={ticked.includes(element.name)}
            onToggle={() => list.toggle(element.name)} />
        ))}
      </div>
    </div>
  )
}

function ElementChip({ element, isTicked, onToggle }: { element: PickableElement; isTicked: boolean; onToggle: () => void }) {
  const { tr } = useTr()
  const source = element.label || tr('la sélection', 'the selection')
  return (
    <button type="button" aria-pressed={isTicked} onClick={onToggle}
      title={element.node || tr('Publie ce qui est sélectionné', 'Publishes what is selected')}
      style={{
        padding: '5px 10px', borderRadius: 6, cursor: 'pointer', maxWidth: '100%',
        fontFamily: 'var(--mono)', fontSize: 11, fontWeight: isTicked ? 600 : 400,
        border: isTicked ? '1px solid var(--rule-3)' : '1px solid var(--rule-2)',
        background: isTicked ? 'var(--accent-soft)' : 'var(--paper-2)',
        color: isTicked ? 'var(--accent-hi)' : 'var(--ink-3)',
        overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap',
      }}>
      {element.name} · {source}
    </button>
  )
}
