// ImageTab.tsx: the image settings of the USD render (Render page): size, samples, engine, camera and AOVs.
// Each level (project, sequence, shot) keeps only what it changes. The next render of a shot takes the changes in.

import { useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { toast } from 'sonner'
import { Plus, RotateCcw } from 'lucide-react'
import type { RenderShot } from '../../api/client'
import { chooseRenderValue, readRenderChoices, releaseRenderValue } from '../../api/usdRender'
import type { RenderAov, RenderChange, RenderChoices, RenderLevel, RenderPlace, RenderValue } from '../../api/usdRender'
import { Select, SelectContent, SelectItem, SelectTrigger } from '../../components/shared/ui'
import { Banner, Check, Row, Section, Toggle, btn, disabledIf, errMsg, hint, input, sel, useTr } from './renderUi'
import type { Tr } from './renderUi'

const LEVELS: RenderLevel[] = ['shot', 'sequence', 'project']   // the strongest first
const ASSEMBLED_CAMERA = 'auto'                                 // a Select takes no empty value

interface Origin { level: RenderLevel; change: RenderChange }

/** What the lines of the tab share: the level shown, and how to change it. */
interface Editor {
  level: RenderLevel
  choices: RenderChoices
  busy: boolean
  choose: (key: string, value: RenderValue) => void
  release: (key: string) => void
}

export function ImageTab({ project, shots }: { project: string; shots: RenderShot[] }) {
  const { tr } = useTr()
  const [level, setLevel] = useState<RenderLevel>('project')
  const [sequence, setSequence] = useState('')
  const [shot, setShot] = useState('')
  const [choices, setChoices] = useState<RenderChoices | null>(null)
  const [error, setError] = useState('')
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)

  const place: RenderPlace = { sequence: level === 'project' ? '' : sequence, shot: level === 'shot' ? shot : '' }
  const isPlaced = level === 'project' || (!!place.sequence && (level === 'sequence' || !!place.shot))

  useEffect(() => {
    let live = true
    setChoices(null)
    setError('')
    if (!isPlaced) return
    readRenderChoices(project, { sequence: place.sequence, shot: place.shot })
      .then(read => { if (live) setChoices(read) })
      .catch(problem => { if (live) setError(errMsg(problem)) })
    return () => { live = false }
  }, [project, isPlaced, place.sequence, place.shot])

  const apply = async (request: Promise<RenderChoices>) => {
    setBusy(true)
    try {
      setChoices(await request)
      setReason('')
    } catch (problem) {
      toast.error(errMsg(problem))
    } finally {
      setBusy(false)
    }
  }

  const editor = choices && {
    level, choices, busy,
    choose: (key: string, value: RenderValue) => { void apply(chooseRenderValue(project, place, key, value, reason)) },
    release: (key: string) => { void apply(releaseRenderValue(project, place, key)) },
  }

  return (
    <>
      <Section title={tr('Pour qui', 'For whom')}
        note={<div style={hint}>{tr(
          'Le plan l\'emporte sur la séquence, la séquence sur le projet. Un changement est pris au prochain rendu.',
          'The shot wins over the sequence, the sequence over the project. A change is taken in by the next render.')}</div>}>
        <PlacePicker shots={shots} level={level} sequence={sequence} shot={shot} isBusy={busy}
          setLevel={setLevel} setSequence={next => { setSequence(next); setShot('') }} setShot={setShot} />
        <Row label={tr('Pourquoi (facultatif)', 'Why (optional)')}>
          <input style={input} value={reason} onChange={event => setReason(event.target.value)}
            placeholder={tr('Noté avec le prochain changement', 'Kept with the next change')} />
        </Row>
      </Section>
      {error && <Banner color="var(--err)">{error}</Banner>}
      {!isPlaced && <div style={hint}>{tr('Choisis une séquence ou un plan.', 'Pick a sequence or a shot.')}</div>}
      {editor && (
        <>
          <Section title="Image"><ImageSettingsForm editor={editor} /></Section>
          <Section title={tr('Passes (AOV)', 'AOVs')}><AovList editor={editor} /></Section>
        </>
      )}
    </>
  )
}

function PlacePicker({ shots, level, sequence, shot, isBusy, setLevel, setSequence, setShot }: {
  shots: RenderShot[]; level: RenderLevel; sequence: string; shot: string; isBusy: boolean
  setLevel: (level: RenderLevel) => void; setSequence: (name: string) => void; setShot: (name: string) => void
}) {
  const { tr } = useTr()
  const sequences = [...new Set(shots.map(item => item.seq))]
  const inSequence = shots.filter(item => item.seq === sequence)
  const levels = [...LEVELS].reverse().map(id => ({ id, label: levelName(id, tr) }))
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap', ...disabledIf(isBusy) }}>
      <Toggle value={level} options={levels} onChange={id => setLevel(id as RenderLevel)} />
      {level !== 'project' && (
        <div style={{ width: 150 }}>
          <Select value={sequence} onValueChange={setSequence}>
            <SelectTrigger style={sel}>{!sequence && tr('Séquence', 'Sequence')}</SelectTrigger>
            <SelectContent>{sequences.map(name => <SelectItem key={name} value={name}>{name}</SelectItem>)}</SelectContent>
          </Select>
        </div>
      )}
      {level === 'shot' && (
        <div style={{ width: 150 }}>
          <Select value={shot} onValueChange={setShot}>
            <SelectTrigger style={{ ...sel, ...disabledIf(!sequence) }}>{!shot && tr('Plan', 'Shot')}</SelectTrigger>
            <SelectContent>
              {inSequence.map(item => <SelectItem key={item.shot} value={item.shot}>{item.shot}</SelectItem>)}
            </SelectContent>
          </Select>
        </div>
      )}
    </div>
  )
}

function ImageSettingsForm({ editor }: { editor: Editor }) {
  const { tr } = useTr()
  const { settings, cameras, engines } = editor.choices
  const [width, height] = settings.resolution
  return (
    <>
      <ValueLine editor={editor} name="resolution" label={tr('Taille de l\'image', 'Image size')}>
        <NumberInput value={width} onCommit={next => editor.choose('resolution', [next, height])} />
        <span style={hint}>x</span>
        <NumberInput value={height} onCommit={next => editor.choose('resolution', [width, next])} />
      </ValueLine>
      <ValueLine editor={editor} name="samples" label={tr('Rayons par pixel', 'Samples per pixel')}>
        <NumberInput value={settings.samples} onCommit={next => editor.choose('samples', next)} />
      </ValueLine>
      <ValueLine editor={editor} name="engine" label={tr('Moteur Karma', 'Karma engine')}>
        <Toggle value={settings.engine} options={engines.map(id => ({ id, label: id.toUpperCase() }))}
          onChange={id => editor.choose('engine', id)} />
      </ValueLine>
      <ValueLine editor={editor} name="motion_blur" label={tr('Flou de mouvement', 'Motion blur')}>
        <Check label={tr('Activé', 'On')} checked={settings.motion_blur} onChange={on => editor.choose('motion_blur', on)} />
      </ValueLine>
      <ValueLine editor={editor} name="overscan" label={tr('Marge autour de l\'image (overscan)', 'Margin around the image (overscan)')}>
        <NumberInput value={settings.overscan} min={0} onCommit={next => editor.choose('overscan', next)} />
        <span style={hint}>{tr('% de chaque côté, 0 pour aucune', '% on each side, 0 for none')}</span>
      </ValueLine>
      {editor.level === 'shot' && (
        <ValueLine editor={editor} name="camera" label={tr('Caméra', 'Camera')}>
          <div style={{ width: 260 }}>
            <Select value={settings.camera || ASSEMBLED_CAMERA}
              onValueChange={path => editor.choose('camera', path === ASSEMBLED_CAMERA ? '' : path)}>
              <SelectTrigger style={sel} />
              <SelectContent>
                <SelectItem value={ASSEMBLED_CAMERA}>{tr('Celle du plan', 'The one of the shot')}</SelectItem>
                {cameras.map(path => <SelectItem key={path} value={path}>{path}</SelectItem>)}
              </SelectContent>
            </Select>
          </div>
        </ValueLine>
      )}
    </>
  )
}

function AovList({ editor }: { editor: Editor }) {
  const { aovs, changes, standardAovs } = editor.choices
  const changed = LEVELS.flatMap(level => Object.keys(changes[level])).filter(key => key.startsWith('aov/'))
  const names = [...new Set([...standardAovs, ...Object.keys(aovs), ...changed.map(key => key.slice('aov/'.length))])]

  const toggle = (name: string, on: boolean) => {
    const here = changes[editor.level][`aov/${name}`]
    // Undo what this level said, else say the opposite of the levels above it.
    if (here && here.value !== on) editor.release(`aov/${name}`)
    else editor.choose(`aov/${name}`, on)
  }

  return (
    <>
      {names.map(name => (
        <ValueLine key={name} editor={editor} name={`aov/${name}`}
          label={<Check label={name} checked={name in aovs} onChange={on => toggle(name, on)} />}>
          <span style={{ ...hint, fontFamily: 'var(--mono)' }}>{aovs[name]?.source}</span>
        </ValueLine>
      ))}
      <NewAov editor={editor} />
    </>
  )
}

/** Adds the light of a light path to the image file: a light group, or what a material emits. */
function NewAov({ editor }: { editor: Editor }) {
  const { tr } = useTr()
  const [name, setName] = useState('')
  const [path, setPath] = useState('')
  const isReady = /^[A-Za-z_]\w*$/.test(name) && !!path.trim()

  const add = () => {
    const aov: RenderAov = { source: path.trim(), source_type: 'lpe', data_type: 'color3f', pixel_format: 'color3h' }
    editor.choose(`aov/${name}`, aov)
    setName('')
    setPath('')
  }

  return (
    <div style={{ display: 'flex', alignItems: 'flex-end', gap: 8, flexWrap: 'wrap', paddingTop: 10, borderTop: '1px solid var(--rule)' }}>
      <div style={{ width: 160 }}>
        <Row label={tr('Nouvelle passe', 'New AOV')}>
          <input style={input} value={name} placeholder="keyLight" onChange={event => setName(event.target.value)} />
        </Row>
      </div>
      <div style={{ flex: 1, minWidth: 220 }}>
        <Row label={tr('Chemin de lumière (LPE)', 'Light path (LPE)')}>
          <input style={{ ...input, fontFamily: 'var(--mono)' }} value={path} placeholder="C.*<L.'key'>"
            onChange={event => setPath(event.target.value)} />
        </Row>
      </div>
      <button type="button" style={{ ...btn(), ...disabledIf(!isReady || editor.busy) }} onClick={add}>
        <Plus size={12} />{tr('Ajouter', 'Add')}
      </button>
    </div>
  )
}

/** A value, who decided it, and the way back to the level above when this level did. */
function ValueLine({ editor, name, label, children }: { editor: Editor; name: string; label: ReactNode; children: ReactNode }) {
  const { tr } = useTr()
  const origin = findOrigin(editor.choices, name)
  return (
    <div style={{
      display: 'grid', gridTemplateColumns: '170px minmax(0, 1fr) minmax(0, 1fr) 26px', alignItems: 'center', gap: 10,
      minHeight: 28, ...disabledIf(editor.busy),
    }}>
      <div style={{ fontSize: 12, color: 'var(--ink-2)' }}>{label}</div>
      <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>{children}</div>
      <div style={hint}>{origin ? originText(origin, tr) : tr('Réglage de départ', 'Default')}</div>
      {origin?.level === editor.level && (
        <button type="button" style={{ ...btn(), padding: 5 }} onClick={() => editor.release(name)}
          title={tr('Revenir au réglage du dessus', 'Back to the setting above')}>
          <RotateCcw size={12} />
        </button>
      )}
    </div>
  )
}

/** Gives the number once typed, on Enter or when the field is left. */
function NumberInput({ value, min = 1, onCommit }: { value: number; min?: number; onCommit: (value: number) => void }) {
  const [text, setText] = useState(String(value))
  useEffect(() => setText(String(value)), [value])

  const commit = () => {
    const typed = Number(text)
    // Shown again as it is until the new value is accepted.
    setText(String(value))
    if (Number.isInteger(typed) && typed >= min && typed !== value) onCommit(typed)
  }

  return (
    <input style={{ ...input, width: 80 }} inputMode="numeric" value={text} onChange={event => setText(event.target.value)}
      onBlur={commit} onKeyDown={event => { if (event.key === 'Enter') event.currentTarget.blur() }} />
  )
}

function findOrigin(choices: RenderChoices, name: string): Origin | null {
  const level = LEVELS.find(candidate => name in choices.changes[candidate])
  return level ? { level, change: choices.changes[level][name] } : null
}

function originText({ level, change }: Origin, tr: Tr): string {
  return [levelName(level, tr), change.by, change.reason].filter(Boolean).join(' · ')
}

function levelName(level: RenderLevel, tr: Tr): string {
  const names: Record<RenderLevel, [string, string]> = {
    project: ['Projet', 'Project'], sequence: ['Séquence', 'Sequence'], shot: ['Plan', 'Shot'],
  }
  return tr(...names[level])
}
