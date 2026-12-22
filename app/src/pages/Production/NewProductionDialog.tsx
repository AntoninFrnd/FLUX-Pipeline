import { useEffect, useState } from 'react'
import * as Dialog from '@radix-ui/react-dialog'
import { X } from 'lucide-react'
import { api } from '../../api/client'
import type { ProductionState } from '../../types'
import type { Selection } from './Production'
import { createShotBatch } from './taskActions'
import { TYPE_ORDER } from './util'
import { useProfile } from '../../hooks/useProfile'
import type { CreateKind } from './CreateMenu'
import { SEQ_PADDING, formatNumber, formatToken } from '../../lib/fluxNaming'
import { useTr } from '../../i18n'

interface Props {
  project: string; mode: 'asset' | 'shot'; state: ProductionState
  setState: (patch: (prev: ProductionState) => ProductionState) => void
  selection: Selection; setSelection: (selection: Selection) => void; onClose: () => void
  initialKind?: CreateKind   // chosen in the Create menu (retake 05)
}

const KIND_LABEL: Record<string, string> = { shot: 'Shot', seq: 'Séquence', asset: 'Asset', group: 'Groupe' }
const KIND_LABEL_EN: Record<string, string> = { shot: 'Shot', seq: 'Sequence', asset: 'Asset', group: 'Group' }

export function NewProductionDialog({ project, mode, state, setState, selection, setSelection, onClose, initialKind }: Props) {
  const { tr } = useTr()
  const [kind, setKind] = useState<string>(initialKind && !(initialKind === 'shot' && !state.sequences.length)
    ? initialKind : mode === 'shot' ? state.sequences.length ? 'shot' : 'seq' : 'asset')
  const [seqId, setSeqId] = useState(selection.kind === 'seq' ? selection.id : selection.kind === 'shot' ? state.shots.find(s => s.id === selection.id)?.seq_id ?? '' : state.sequences[0]?.id ?? '')
  const [category, setCategory] = useState('char')
  const [categories, setCategories] = useState<string[]>([...TYPE_ORDER])
  const profile = useProfile(project)
  const [name, setName] = useState('')
  const [main, setMain] = useState('')
  const [secondary, setSecondary] = useState('')
  const [label, setLabel] = useState('')
  const [count, setCount] = useState(1)
  const [error, setError] = useState('')
  useEffect(() => { void api.getTokens(project).then(r => {
    // fxrig is no longer created from Production (2026-11-06). Known types first, in display order.
    const rank = (c: string) => { const i = (TYPE_ORDER as readonly string[]).indexOf(c); return i < 0 ? TYPE_ORDER.length : i }
    const types = (r.tokens.type ?? []).filter(t => t !== 'fxrig').sort((a, b) => rank(a) - rank(b))
    if (types.length) { setCategories(types); setCategory(types.includes('char') ? 'char' : types[0]) }
  }).catch(() => {}) }, [project])
  const create = () => {
    const id = () => `${kind}_${crypto.randomUUID()}`
    try {
      let next = state, selected: Selection = { kind: 'none' }
      if (kind === 'shot') {
        next = createShotBatch(state, seqId, count, main, secondary, label, id)
        selected = { kind: 'shot', id: next.shots.find(s => !state.shots.some(old => old.id === s.id))!.id }
      } else if (kind === 'seq') {
        const nums = state.sequences.map(s => Number(s.name)).filter(Number.isFinite)
        const n = (main ? Number(main) * 10 : (Math.floor(Math.max(0, ...nums) / 10) + 1) * 10) + Number(secondary || 0)
        if (n <= 0 || n > 9999) throw new Error(tr('Numéro de séquence invalide.', 'Invalid sequence number.'))
        const seqName = formatNumber(n, SEQ_PADDING)
        if (state.sequences.some(s => s.name === seqName)) throw new Error(tr('Cette séquence existe déjà.', 'This sequence already exists.'))
        const newId = id()
        next = { ...state, sequences: [...state.sequences, { id: newId, name: seqName, label: label.trim() || undefined, order: state.sequences.length, steps: [], assets: [], step_details: {}, origin: 'user' }] }
        selected = { kind: 'seq', id: newId }
      } else {
        const token = formatToken(name)
        if (!/^[A-Z0-9_]+$/.test(token)) throw new Error(tr('Utilisez un nom composé de lettres, chiffres ou underscores.', 'Use a name made of letters, digits or underscores.'))
        const newId = id()
        if (kind === 'asset') {
          if (state.assets.some(a => a.type === category && a.name === token)) throw new Error(tr('Cet asset existe déjà.', 'This asset already exists.'))
          next = { ...state, assets: [...state.assets, { id: newId, type: category, name: token, group_id: null, order: state.assets.length, steps: [], step_details: {}, origin: 'user' }] }
          selected = { kind: 'asset', id: newId }
        } else {
          if (state.asset_groups.some(g => g.type === category && g.name === token)) throw new Error(tr('Ce groupe existe déjà.', 'This group already exists.'))
          next = { ...state, asset_groups: [...state.asset_groups, { id: newId, type: category, name: token, order: state.asset_groups.length }] }
          selected = { kind: 'group', id: newId }
        }
      }
      // The modal is synchronous; validation completes before the store is updated.
      setState(() => next); setSelection(selected); onClose()
    } catch (e) { setError(e instanceof Error ? e.message : tr('Création impossible', 'Could not create')) }
  }
  return <Dialog.Root open onOpenChange={open => { if (!open) onClose() }}><Dialog.Portal>
    <Dialog.Overlay className="production-dialog-overlay" /><Dialog.Content className="production-dialog">
      <div className="production-dialog-heading"><Dialog.Title>Create · {tr(KIND_LABEL[kind] ?? kind, KIND_LABEL_EN[kind] ?? kind)}</Dialog.Title><Dialog.Close aria-label={tr('Fermer', 'Close')}><X size={16} /></Dialog.Close></div>
      <Dialog.Description>{tr('Créer dans', 'Create in')} {project}</Dialog.Description>
      <form onSubmit={e => { e.preventDefault(); create() }} className="production-create-form">
        <label>Type<select value={kind} onChange={e => { setKind(e.target.value); setError('') }}>{mode === 'shot' ? <><option value="shot">Shot</option><option value="seq">{tr('Séquence', 'Sequence')}</option></> : <><option value="asset">Asset</option><option value="group">{tr('Groupe', 'Group')}</option></>}</select></label>
        {mode === 'asset' ? <><label>{tr('Catégorie', 'Category')}<select value={category} onChange={e => setCategory(e.target.value)}>{categories.map(c => <option key={c} value={c}>{profile.plural('type', c)}</option>)}</select></label><label>{tr('Nom', 'Name')}<input autoFocus value={name} onChange={e => setName(e.target.value)} placeholder="HERO" required /></label></> : <>
          {kind === 'shot' && <><label>{tr('Séquence', 'Sequence')}<select required value={seqId} onChange={e => setSeqId(e.target.value)}><option value="">{tr('Choisir une séquence', 'Choose a sequence')}</option>{state.sequences.map(s => <option key={s.id} value={s.id} disabled={Boolean(s.locked)}>{s.name}{s.label ? ` · ${s.label}` : ''}{s.locked ? tr(' · verrouillée', ' · locked') : ''}</option>)}</select></label><label>{tr('Nombre de shots', 'Number of shots')}<input type="number" min={1} max={1000} required value={count} onChange={e => setCount(Number(e.target.value))} /></label></>}
          <div className="production-number-fields"><label>{tr('Numéro principal', 'Main number')}<input inputMode="numeric" pattern="[0-9]{0,3}" maxLength={3} value={main} onChange={e => setMain(e.target.value.replace(/\D/g, ''))} placeholder="Auto" /></label><label>{tr('Secondaire', 'Secondary')}<input inputMode="numeric" pattern="[0-9]?" maxLength={1} value={secondary} onChange={e => setSecondary(e.target.value.replace(/\D/g, ''))} placeholder="0" /></label></div>
          <p className="tracking-muted">{tr('1 + 0 → 0010. Les shots suivants avancent par pas de 10.', '1 + 0 → 0010. The next shots advance in steps of 10.')}</p><label>{tr('Libellé', 'Label')}<input value={label} onChange={e => setLabel(e.target.value)} placeholder={tr('Optionnel', 'Optional')} /></label>
        </>}
        {error && <p role="alert">{error}</p>}<div className="production-dialog-actions"><Dialog.Close>{tr('Annuler', 'Cancel')}</Dialog.Close><button type="submit">{kind === 'shot' && count > 1 ? tr(`Créer ${count} shots`, `Create ${count} shots`) : tr('Créer', 'Create')}</button></div>
      </form>
    </Dialog.Content>
  </Dialog.Portal></Dialog.Root>
}
