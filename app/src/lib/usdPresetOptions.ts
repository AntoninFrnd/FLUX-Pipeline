// usdPresetOptions.ts — options of each USD preset FLUX writes itself (2026-09-26,
// ADR 0034). One preset = one department, so only the options that make sense for it
// are shown: model never offers skeletons or materials, anim never offers UVs, etc.
// The values travel as `options` to POST /dcc/maya/export-usd (keys read by
// backend/dcc/maya/maya_usd_presets.py). "custom" is not here: Maya writes the file
// with every mayaUSDExport option (lib/mayaExportOptions.ts, USD schema).

import type { ExportOption } from './mayaExportOptions'
import type { UsdDepartment } from '../api/client'
import { trNow } from '../i18n'

export type UsdPreset = 'model' | 'rig' | 'groom' | 'anim' | 'cfx' | 'look' | 'camera' | 'light'

// What FLUX can list in Maya before the export.
export type MayaListedPreset = Exclude<UsdPreset, 'groom' | 'cfx'>

export function isListedInMaya(preset: UsdPreset): preset is MayaListedPreset {
  return preset !== 'groom' && preset !== 'cfx'
}

const ANIM: ExportOption[] = [
  { key: 'interpolation', label: 'Interpolation', type: 'enum', default: 'smooth', tier: 'common',
    choices: [{ value: 'smooth', label: 'Smooth (courbes)', labelEn: 'Smooth (curves)' }, { value: 'held', label: 'Step (clés tenues)', labelEn: 'Step (held keys)' }] },
  { key: 'translate', label: 'Translations', type: 'enum', default: 'all', tier: 'common',
    choices: [
      { value: 'none', label: 'Aucune (rotations seules)', labelEn: 'None (rotations only)' },
      { value: 'root', label: 'Root motion (auto)' },
      { value: 'all', label: 'Toutes les animées', labelEn: 'All animated ones' },
    ] },
  { key: 'reduce', label: "Réduire les clés (sans changer l'anim)", labelEn: 'Reduce keys (without changing the anim)', type: 'bool', default: true, tier: 'advanced' },
]

// Shot cameras (TYPE LAYOUT) and shot lights (TYPE LIGHT), 2026-09-27.
const CAMERA: ExportOption[] = [
  { key: 'animated', label: 'Animation (bake par image)', labelEn: 'Animation (baked per frame)', type: 'bool', default: true, tier: 'common',
    hint: 'Transform + focale échantillonnées sur la plage ; une caméra fixe reste statique.', hintEn: 'Transform + focal length sampled over the range; a fixed camera stays static.' },
]
const LIGHT: ExportOption[] = [
  { key: 'animated', label: 'Animation (bake par image)', labelEn: 'Animation (baked per frame)', type: 'bool', default: true, tier: 'common',
    hint: 'Transform + intensité échantillonnées sur la plage ; une lumière fixe reste statique.', hintEn: 'Transform + intensity sampled over the range; a fixed light stays static.' },
]

export const USD_PRESET_SCHEMAS: Record<UsdPreset, ExportOption[]> = {
  // The native export of the software has no option for these departments.
  model: [], rig: [], groom: [], look: [], cfx: [],
  anim: ANIM, camera: CAMERA, light: LIGHT,
}

// Presets that read a frame range (the others are a rest state).
export const ANIMATED_PRESETS: ReadonlySet<UsdPreset> = new Set<UsdPreset>(['anim', 'cfx', 'camera', 'light'])

// Asset / shot step -> preset (the department FLUX writes for that step).
export function presetForStep(step: string, shot = false): UsdPreset | null {
  if (shot) return step === 'anim' || step === 'cfx' ? step : step === 'layout' ? 'camera' : step === 'light' ? 'light' : null
  return ({ geo: 'model', rig: 'rig', groom: 'groom', anim: 'anim', shading: 'look' } as Record<string, UsdPreset>)[step] ?? null
}

// What the software exports itself, checked by FLUX: the departments of an asset, the motion of the elements of a shot.
export function nativeDepartment(preset: UsdPreset | null, shot = false): UsdDepartment | null {
  if (shot) return preset === 'anim' || preset === 'cfx' ? preset : null
  return preset === 'model' || preset === 'groom' || preset === 'look' || preset === 'rig' ? preset : null
}

export function defaultPresetOptions(): Record<UsdPreset, Record<string, unknown>> {
  const out = {} as Record<UsdPreset, Record<string, unknown>>
  for (const [k, schema] of Object.entries(USD_PRESET_SCHEMAS) as [UsdPreset, ExportOption[]][]) {
    out[k] = Object.fromEntries(schema.map(o => [o.key, o.default]))
  }
  return out
}

// The attributes each preset writes, as USD names them and as Houdini reads them
// (SideFX: SOP Import / USD Skin Import).
export interface ExportedAttr {
  usd: string              // name in the USD file
  houdini: string          // what it becomes once imported in Houdini SOPs
  what: string
}

export function exportedAttrs(preset: UsdPreset, opts: Record<string, unknown>): ExportedAttr[] {
  if (preset === 'anim') {
    return [
      { usd: 'SkelAnimation.rotations', houdini: trNow('transform (joints animés)', 'transform (animated joints)'), what: 'rotations' },
      ...(opts.translate && opts.translate !== 'none'
        ? [{ usd: 'SkelAnimation.translations', houdini: 'P (joints)', what: 'translations' }]
        : []),
    ]
  }
  if (preset === 'camera') {
    return [
      { usd: trNow('Caméra (/cameras/<nom>)', 'Camera (/cameras/<name>)'), houdini: trNow('caméra LOP', 'camera LOP'), what: trNow('focale, apertures, clipping', 'focal length, apertures, clipping') },
      { usd: 'xformOp:transform', houdini: 'transform', what: opts.animated === false ? 'position' : trNow('position animée', 'animated position') },
    ]
  }
  if (preset === 'light') {
    return [
      { usd: trNow('UsdLux (/lights/<nom>)', 'UsdLux (/lights/<name>)'), houdini: 'light LOP', what: trNow('type, couleur, intensité, cône', 'type, color, intensity, cone') },
      { usd: 'xformOp:transform', houdini: 'transform', what: opts.animated === false ? 'position' : trNow('position animée', 'animated position') },
    ]
  }
  return []
}
