// fluxNaming.ts — TS mirror of bricks/flux_naming naming.py (ADR 0097, amended by D61).
// One place for the front: token formatting, filename building and parsing.
//
// A token value is letters and digits only, camelCase for several words ("oldTree"): '_'
// separates the slots of a file name, so it never appears inside a value.
//   asset: {project}_{type}_{name}_{step}_{task}_{variant}_{version}.ext
//   shot:  {project}[_ep{ep}]_sq{seq}_sh{shot}_{step}_{task}_{variant}_{version}.ext
// {version} is vNNN or "last". Keep in step with naming.py (same inputs, same outputs).

export const LAST_LABEL = 'last'
export const DEFAULT_VARIANT = 'main'
export const EP_PREFIX = 'ep'
export const SEQ_PREFIX = 'sq'
export const SHOT_PREFIX = 'sh'
// Padding of the bare seq / shot / ep numbers (flux_naming.constants).
export const EP_PADDING = 3
export const SEQ_PADDING = 3
export const SHOT_PADDING = 4

const VALUE_RE = /^[a-z0-9][A-Za-z0-9]*$/
const VERSION_RE = /^v(\d+)$/
const EP_RE = new RegExp(`^${EP_PREFIX}(\\d+)$`)
const SEQ_RE = new RegExp(`^${SEQ_PREFIX}(\\d+)$`)
const SHOT_RE = new RegExp(`^${SHOT_PREFIX}(\\d+)$`)
const COMPOUND_EXTS = ['.bgeo.sc', '.bgeo.gz', '.geo.sc', '.geo.gz']

/** "Big Rock_01" -> "bigRock01", "CHAR" -> "char"; an existing value ("oldTree") is kept. */
export function formatToken(raw: string): string {
  const ascii = String(raw ?? '').normalize('NFD').replace(/[̀-ͯ]/g, '')
  const out: string[] = []
  for (let word of ascii.split(/[^A-Za-z0-9]+/)) {
    if (!word) continue
    if (word === word.toUpperCase() && /[A-Z]/.test(word)) word = word.toLowerCase()
    const head = out.length ? word[0].toUpperCase() : word[0].toLowerCase()
    out.push(head + word.slice(1))
  }
  return out.join('')
}

/** Error message when *value* is not a valid token value, else null. */
export function validateToken(value: string): string | null {
  if (!value) return 'Token cannot be empty.'
  if (!VALUE_RE.test(value)) return `Token must be letters and digits only, camelCase for several words (e.g. 'oldTree'): '${value}'`
  return null
}

export const isVersionLabel = (value: string): boolean => value === LAST_LABEL || VERSION_RE.test(value ?? '')

export const formatVersion = (n: number, padding = 3): string => `v${String(Math.trunc(n)).padStart(padding, '0')}`

/** Bare numbers used as folder and token values: seq 10 -> "010", shot 20 -> "0020". */
export const formatNumber = (n: number | string, padding: number): string => String(parseInt(String(n), 10)).padStart(padding, '0')

const join = (parts: string[], ext: string): string => {
  const e = (ext ?? '').replace(/^\./, '').toLowerCase()
  return e ? `${parts.join('_')}.${e}` : parts.join('_')
}

export function buildAssetFilename(
  project: string, type: string, name: string, step: string, task: string,
  variant = DEFAULT_VARIANT, version = LAST_LABEL, ext = '',
): string {
  const parts = [project, type, name, step, task, variant || DEFAULT_VARIANT].map(formatToken)
  return join([...parts, version.toLowerCase()], ext)
}

export function buildShotFilename(
  project: string, seq: string, shot: string, step: string, task: string,
  variant = DEFAULT_VARIANT, version = LAST_LABEL, ext = '', ep = '',
): string {
  const parts = [formatToken(project)]
  if (ep) parts.push(`${EP_PREFIX}${formatToken(ep)}`)
  parts.push(`${SEQ_PREFIX}${formatToken(seq)}`, `${SHOT_PREFIX}${formatToken(shot)}`)
  parts.push(...[step, task, variant || DEFAULT_VARIANT].map(formatToken))
  return join([...parts, version.toLowerCase()], ext)
}

export function splitExtension(filename: string): [string, string] {
  const low = filename.toLowerCase()
  for (const comp of COMPOUND_EXTS) {
    if (low.endsWith(comp) && filename.length > comp.length) return [filename.slice(0, -comp.length), comp.slice(1)]
  }
  const i = filename.lastIndexOf('.')
  return i > 0 ? [filename.slice(0, i), filename.slice(i + 1)] : [filename, '']
}

export interface ParsedFluxName {
  project: string; type: string; name: string; ep: string; seq: string; shot: string
  step: string; task: string; variant: string; version: string; extension: string; isShot: boolean
}

/** Parse a FLUX filename (extension and version optional); null when it does not follow the convention. */
export function parseFilename(filename: string): ParsedFluxName | null {
  const [stem, ext] = splitExtension(filename)
  const parts = stem.split('_')
  if (parts.some(p => !VALUE_RE.test(p))) return null
  const version = isVersionLabel(parts[parts.length - 1]) ? parts[parts.length - 1] : ''
  const core = version ? parts.slice(0, -1) : parts
  const out: ParsedFluxName = {
    project: core[0] ?? '', type: '', name: '', ep: '', seq: '', shot: '', step: '', task: '',
    variant: '', version, extension: ext, isShot: false,
  }
  let i = 1
  const ep = core.length > i ? EP_RE.exec(core[i]) : null
  if (ep) i += 1
  const seq = core.length > i ? SEQ_RE.exec(core[i]) : null
  const shot = seq && core.length > i + 1 ? SHOT_RE.exec(core[i + 1]) : null
  if (seq && shot) {
    const rest = core.slice(i + 2)
    if (rest.length !== 3) return null
    return { ...out, ep: ep ? ep[1] : '', seq: seq[1], shot: shot[1], step: rest[0], task: rest[1], variant: rest[2], isShot: true }
  }
  if (ep || core.length !== 6) return null
  return { ...out, type: core[1], name: core[2], step: core[3], task: core[4], variant: core[5] }
}

/** Filename without version and extension ("..._main_v003.ma" -> "..._main"). */
export function getBaseName(filename: string): string {
  const parts = splitExtension(filename)[0].split('_')
  if (parts.length && isVersionLabel(parts[parts.length - 1])) parts.pop()
  return parts.join('_')
}
