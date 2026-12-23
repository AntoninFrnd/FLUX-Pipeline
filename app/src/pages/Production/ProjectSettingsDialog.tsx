// ProjectSettingsDialog - advanced settings of a project, shown right after its creation
// (creating) or later from Production > Settings. Closing it never touches the project.
// The form is generated from project.json and its schema (backend PROJECT_SCHEMA): every
// property shows up with its "title", except those flagged "x-flux-hidden". A key present
// in project.json but missing from the schema still shows up, its field inferred from the
// value. The values start on the project defaults; "Passer" keeps them untouched.
// Two exceptions: the software versions are lists of what this PC has, the Rez packages sit in Advanced.

import { useEffect, useState } from 'react'
import * as Dialog from '@radix-ui/react-dialog'
import { X } from 'lucide-react'
import { api } from '../../api/client'
import { useTr } from '../../i18n'
import { SOFTWARE } from '../../lib/dccs'

type Schema = {
  type?: string
  enum?: unknown[]
  title?: string
  properties?: Record<string, Schema>
  items?: Schema
  minItems?: number
  maxItems?: number
  additionalProperties?: Schema | boolean
  default?: unknown
  'x-flux-hidden'?: boolean
}
type Json = Record<string, unknown>

const isObject = (v: unknown): v is Json => typeof v === 'object' && v !== null && !Array.isArray(v)

// Schema of a value the backend schema does not describe yet.
function inferSchema(value: unknown): Schema {
  if (typeof value === 'number') return { type: 'number' }
  if (typeof value === 'boolean') return { type: 'boolean' }
  if (typeof value === 'string') return { type: 'string' }
  if (Array.isArray(value)) return { type: 'array', items: value.length && typeof value[0] === 'number' ? { type: 'number' } : { type: 'string' } }
  if (isObject(value)) return { type: 'object', properties: Object.fromEntries(Object.entries(value).map(([k, v]) => [k, inferSchema(v)])) }
  return {}
}

// Visible keys of an object: the schema ones first (in their order), then the unknown ones.
function visibleKeys(schema: Schema, value: Json): string[] {
  const props = schema.properties ?? {}
  const keys = [...Object.keys(props), ...Object.keys(value).filter(k => !(k in props))]
  return keys.filter(k => !props[k]?.['x-flux-hidden'])
}

const label = (key: string, schema: Schema) => schema.title ?? key.replace(/_/g, ' ')

// Text field committed on blur (lists and KEY=VALUE maps would lose a half-typed entry otherwise).
function BlurText({ value, onCommit, multiline, placeholder }: { value: string; onCommit: (text: string) => void; multiline?: boolean; placeholder?: string }) {
  const [text, setText] = useState(value)
  useEffect(() => setText(value), [value])
  return multiline
    ? <textarea value={text} placeholder={placeholder} rows={3} onChange={e => setText(e.target.value)} onBlur={() => onCommit(text)} />
    : <input value={text} placeholder={placeholder} onChange={e => setText(e.target.value)} onBlur={() => onCommit(text)} />
}

function Field({ name, schema, value, onChange }: { name: string; schema: Schema; value: unknown; onChange: (v: unknown) => void }) {
  const { tr } = useTr()
  const s = Object.keys(schema).length ? schema : inferSchema(value)
  const title = label(name, s)
  if (s.enum) {
    return <label>{title}<select value={String(value ?? s.default ?? '')} onChange={e => onChange(s.enum!.find(o => String(o) === e.target.value))}>
      {s.enum.map(o => <option key={String(o)} value={String(o)}>{String(o)}</option>)}
    </select></label>
  }
  if (s.type === 'boolean') {
    return <label className="project-settings-check"><input type="checkbox" checked={Boolean(value)} onChange={e => onChange(e.target.checked)} />{title}</label>
  }
  if (s.type === 'number' || s.type === 'integer') {
    return <label>{title}<input type="number" step={s.type === 'integer' ? 1 : 'any'} value={value === undefined || value === null ? '' : String(value)}
      onChange={e => onChange(e.target.value === '' ? null : Number(e.target.value))} /></label>
  }
  if (s.type === 'string') {
    return <label>{title}<input value={String(value ?? '')} onChange={e => onChange(e.target.value)} /></label>
  }
  if (s.type === 'array') {
    const list = Array.isArray(value) ? value : []
    const numeric = s.items?.type === 'number' || s.items?.type === 'integer'
    // Fixed size numeric tuple (resolution): one field per item.
    if (numeric && s.minItems && s.minItems === s.maxItems) {
      return <label>{title}<div className="project-settings-tuple">{Array.from({ length: s.minItems }, (_, i) =>
        <input key={i} type="number" step={s.items?.type === 'integer' ? 1 : 'any'} value={list[i] === undefined || list[i] === null ? '' : String(list[i])}
          onChange={e => { const next = [...list]; next[i] = e.target.value === '' ? null : Number(e.target.value); onChange(next) }} />)}
      </div></label>
    }
    if (!s.items || ['string', 'number', 'integer'].includes(s.items.type ?? '')) {
      return <label>{title}<BlurText value={list.join(', ')} placeholder={tr('valeur, valeur', 'value, value')} onCommit={text => {
        const items = text.split(',').map(t => t.trim()).filter(Boolean)
        onChange(numeric ? items.map(Number) : items)
      }} /></label>
    }
  }
  if (s.type === 'object' && s.properties) {
    const obj = isObject(value) ? value : {}
    const keys = visibleKeys(s, obj)
    if (!keys.length) return null
    return <fieldset className="project-settings-group"><legend>{title}</legend>
      {keys.map(k => <Field key={k} name={k} schema={s.properties?.[k] ?? {}} value={obj[k]} onChange={v => onChange({ ...obj, [k]: v })} />)}
    </fieldset>
  }
  if (s.type === 'object' && isObject(s.additionalProperties) && s.additionalProperties.type === 'string') {
    const obj = isObject(value) ? value : {}
    return <label>{title}<BlurText multiline placeholder={tr('CLÉ=valeur (une par ligne)', 'KEY=value (one per line)')} value={Object.entries(obj).map(([k, v]) => `${k}=${String(v)}`).join('\n')}
      onCommit={text => onChange(Object.fromEntries(text.split('\n').map(l => l.trim()).filter(l => l.includes('=')).map(l => {
        const at = l.indexOf('='); return [l.slice(0, at).trim(), l.slice(at + 1).trim()]
      }).filter(([k]) => k)))} /></label>
  }
  // Any other shape: raw JSON, so a future option is never invisible.
  return <label>{title}<BlurText multiline value={JSON.stringify(value ?? null, null, 2)} onCommit={text => {
    try { onChange(JSON.parse(text)) } catch { /* invalid JSON: keep the previous value */ }
  }} /></label>
}

// One list per software. A version chosen on another PC stays in the list, marked as missing here.
// A software with no version to read and none chosen is left out: there is nothing to pick.
function SoftwareVersions({ value, installed, onChange }: { value: Record<string, string>; installed: Record<string, string[]>; onChange: (v: Record<string, string>) => void }) {
  const { tr } = useTr()
  const choose = (key: string, version: string) => {
    const { [key]: _previous, ...others } = value
    onChange(version ? { ...others, [key]: version } : others)
  }
  return <fieldset className="project-settings-group"><legend>{tr('Version des logiciels', 'Software versions')}</legend>
    {SOFTWARE.map(({ key, name }) => {
      const here = installed[key] ?? []
      const chosen = value[key] ?? ''
      if (!here.length && !chosen) return null
      return <label key={key}>{name}<select value={chosen} onChange={e => choose(key, e.target.value)}>
        <option value="">{tr('Au choix de chaque PC', 'Up to each PC')}</option>
        {chosen && !here.includes(chosen) && <option value={chosen}>{chosen} {tr('(absente de ce PC)', '(not on this PC)')}</option>}
        {here.map(version => <option key={version} value={version}>{version}</option>)}
      </select></label>
    })}
  </fieldset>
}

// creating: the project was just made, the wording says its default values can be kept.
export function ProjectSettingsDialog({ project, onClose, creating = false }: { project: string; onClose: () => void; creating?: boolean }) {
  const { tr } = useTr()
  const [schema, setSchema] = useState<Schema | null>(null)
  const [draft, setDraft] = useState<Json>({})
  const [installed, setInstalled] = useState<Record<string, string[]>>({})
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    api.getProjectConfig(project)
      .then(r => { setSchema(r.schema as Schema); setDraft(r.config); setInstalled(r.installed_versions) })
      .catch(e => setError(e instanceof Error ? e.message : String(e)))
  }, [project])
  const keys = schema ? visibleKeys(schema, draft) : []
  const set = (key: string, value: unknown) => setDraft(prev => ({ ...prev, [key]: value }))
  const field = (k: string) => <Field key={k} name={k} schema={schema?.properties?.[k] ?? {}} value={draft[k]} onChange={v => set(k, v)} />
  const save = async () => {
    setBusy(true); setError('')
    try {
      await api.putProjectConfig(project, Object.fromEntries(keys.map(k => [k, draft[k]])))
      onClose()
    } catch (e) { setError(e instanceof Error ? e.message : String(e)) } finally { setBusy(false) }
  }
  return (
    <Dialog.Root open onOpenChange={open => { if (!open && !busy) onClose() }}><Dialog.Portal><Dialog.Overlay className="production-dialog-overlay" /><Dialog.Content className="production-dialog project-settings-dialog"
      onPointerDownOutside={e => e.preventDefault()}>
      <div className="production-dialog-heading"><Dialog.Title>{tr('Paramètres avancés ·', 'Advanced settings ·')} {project}</Dialog.Title><Dialog.Close disabled={busy} aria-label={tr('Fermer', 'Close')} title={tr('Fermer', 'Close')}><X size={16} /></Dialog.Close></div>
      <Dialog.Description>{creating ? tr('Valeurs par défaut du projet. Modifiez ce qui doit changer ou passez pour les garder.', 'Project default values. Change what needs to or skip to keep them.') : tr('Réglages partagés par toute l’équipe du projet.', 'Settings shared by the whole project team.')}</Dialog.Description>
      <div className="project-settings-form">
        {!schema && !error && <span style={{ color: 'var(--ink-3)' }}>{tr('Chargement...', 'Loading...')}</span>}
        {keys.filter(k => k !== 'rez_packages').map(k => k === 'software_versions'
          ? <SoftwareVersions key={k} value={(draft[k] ?? {}) as Record<string, string>} installed={installed} onChange={v => set(k, v)} />
          : field(k))}
        {schema && <details><summary>{tr('Avancé', 'Advanced')}</summary>{field('rez_packages')}</details>}
      </div>
      {error && <div role="alert" style={{ marginTop: 10 }}>{error}</div>}
      <div className="project-settings-actions">
        <button className="btn primary" disabled={busy || !schema} onClick={() => void save()}>{tr('Enregistrer', 'Save')}</button>
        <button disabled={busy} onClick={onClose}>{creating ? tr('Passer', 'Skip') : tr('Fermer', 'Close')}</button>
      </div>
    </Dialog.Content></Dialog.Portal></Dialog.Root>
  )
}
