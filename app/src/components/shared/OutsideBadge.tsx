// Says that a published USD file adds or changes something outside its department. A warning only:
// every department may publish anything, and the order of the departments decides who wins.
import { TriangleAlert } from 'lucide-react'
import { useTr } from '../../i18n'

const KIND_LABELS: Record<string, [string, string]> = {
  animation: ['animation', 'animation'],
  camera:    ['caméra', 'camera'],
  geometry:  ['géométrie', 'geometry'],
  light:     ['lumière', 'light'],
  material:  ['matériaux', 'materials'],
  placement: ['placement', 'placement'],
  volume:    ['volume', 'volume'],
}

export function OutsideBadge({ kinds }: { kinds?: string[] }) {
  const { tr } = useTr()
  if (!kinds?.length) return null

  const names = kinds.map(kind => {
    const [fr, en] = KIND_LABELS[kind] ?? [kind, kind]
    return tr(fr, en)
  }).join(', ')
  return (
    <span
      title={tr(`Ce fichier contient un édit hors de son département : ${names}`, `This file holds an edit outside its department: ${names}`)}
      style={{ display: 'inline-flex', alignItems: 'center', gap: 4, marginTop: 2, fontSize: 10, color: 'var(--warn)' }}
    >
      <TriangleAlert size={10} strokeWidth={2} style={{ flexShrink: 0 }} />
      {tr('Hors département : ', 'Outside department: ')}{names}
    </span>
  )
}
