// usdPresetOptions.ts — options of each USD preset FLUX writes itself (2026-09-26,
// ADR 0034). One preset = one department, so only the options that make sense for it
// are shown: model never offers skeletons or materials, anim never offers UVs, etc.
// The values travel as `options` to POST /dcc/maya/export-usd (keys read by
// backend/dcc/maya/maya_usd_presets.py). "custom" is not here: Maya writes the file
// with every mayaUSDExport option (lib/mayaExportOptions.ts, USD schema).

import type { ExportOption } from './mayaExportOptions'
import { trNow } from '../i18n'

export type UsdPreset = 'model' | 'rig' | 'anim' | 'look' | 'camera' | 'light'

const MODEL: ExportOption[] = [
  { key: 'uv',      label: 'UV',                     type: 'bool', default: true, tier: 'common' },
  { key: 'normals', label: 'Normales (hard edges)', labelEn: 'Normals (hard edges)',  type: 'bool', default: true, tier: 'common',
    hint: 'Normales par face-vertex : les arêtes dures restent dures dans USD.', hintEn: 'Face-vertex normals: hard edges stay hard in USD.' },
  { key: 'subdivision_scheme', label: 'Subdivision', type: 'enum', default: 'none', tier: 'common',
    choices: [{ value: 'none', label: 'Aucune (polys)', labelEn: 'None (polys)' }, { value: 'catmullClark', label: 'Catmull-Clark' }] },
  { key: 'color_sets', label: 'Color sets', type: 'bool', default: false, tier: 'advanced' },
]

const RIG: ExportOption[] = [
  { key: 'rest_pose', label: 'Pose neutre', labelEn: 'Rest pose', type: 'enum', default: 'bind', tier: 'common',
    choices: [
      { value: 'bind', label: 'Bind pose (skin)' },
      { value: 'zero_ctrls', label: 'Contrôleurs à 0', labelEn: 'Controllers at 0' },
      { value: 'current', label: 'Image courante', labelEn: 'Current frame' },
    ] },
  { key: 'skin', label: 'Poids de skin (boneCapture)', labelEn: 'Skin weights (boneCapture)', type: 'bool', default: true, tier: 'common' },
  { key: 'max_influences', label: 'Influences max / point (0 = toutes)', labelEn: 'Max influences / point (0 = all)', type: 'int', default: 8, tier: 'advanced',
    hint: "USD donne le même nombre d'influences à tous les points : 8 suffit, les poids restants sont renormalisés.", hintEn: 'USD gives every point the same number of influences: 8 is enough, the remaining weights are renormalised.' },
  { key: 'weight_threshold', label: 'Poids minimum', labelEn: 'Minimum weight', type: 'float', default: 0.0001, tier: 'advanced' },
]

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

const LOOK: ExportOption[] = []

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
  model: MODEL, rig: RIG, anim: ANIM, look: LOOK, camera: CAMERA, light: LIGHT,
}

// Presets that read a frame range (the others are a rest state).
export const ANIMATED_PRESETS: ReadonlySet<UsdPreset> = new Set<UsdPreset>(['anim', 'camera', 'light'])

// Asset / shot step -> preset (the department FLUX writes for that step).
export function presetForStep(step: string, shot = false): UsdPreset | null {
  if (shot) return step === 'anim' ? 'anim' : step === 'layout' ? 'camera' : step === 'light' ? 'light' : null
  return ({ geo: 'model', rig: 'rig', anim: 'anim', shading: 'look' } as Record<string, UsdPreset>)[step] ?? null
}

export function defaultPresetOptions(): Record<UsdPreset, Record<string, unknown>> {
  const out = {} as Record<UsdPreset, Record<string, unknown>>
  for (const [k, schema] of Object.entries(USD_PRESET_SCHEMAS) as [UsdPreset, ExportOption[]][]) {
    out[k] = Object.fromEntries(schema.map(o => [o.key, o.default]))
  }
  return out
}

// The attributes each preset writes, as USD names them and as Houdini reads them
// (SideFX: SOP Import / USD Skin Import). `rename` = the artist may rename it in the
// file; the skin primvars are fixed (Houdini rebuilds boneCapture from exactly them).
export interface ExportedAttr {
  usd: string              // name in the USD file (default)
  houdini: string          // what it becomes once imported in Houdini SOPs
  what: string
  rename: boolean
  houdiniName?: string     // "Nomenclature Houdini" fills this (when renamable)
  key?: string             // key in options.renames (defaults to `usd`)
}

export function exportedAttrs(preset: UsdPreset, opts: Record<string, unknown>,
                              colorSets: string[] = []): ExportedAttr[] {
  if (preset === 'model') {
    const out: ExportedAttr[] = [
      { usd: 'points', houdini: 'P', what: 'positions', rename: false },
    ]
    if (opts.normals !== false) out.push({ usd: 'normals', houdini: 'N', what: trNow('normales par face-vertex', 'face-vertex normals'), rename: false })
    if (opts.uv !== false) out.push({ usd: 'primvars:st', houdini: 'uv', what: 'UV', rename: true, houdiniName: 'uv', key: 'st' })
    if (opts.color_sets) {
      for (const cs of colorSets) {
        out.push({ usd: `primvars:${cs}`, houdini: cs, what: 'color set', rename: true, houdiniName: 'Cd', key: cs })
      }
    }
    return out
  }
  if (preset === 'rig') {
    const out: ExportedAttr[] = [
      { usd: 'Skeleton.joints', houdini: trNow('name (points du squelette)', 'name (skeleton points)'), what: 'joints', rename: false },
      { usd: 'Skeleton.restTransforms', houdini: trNow('transform (pose de repos)', 'transform (rest pose)'), what: trNow('pose neutre', 'rest pose'), rename: false },
    ]
    if (opts.skin !== false) {
      out.push({ usd: 'primvars:skel:jointIndices + jointWeights', houdini: 'boneCapture',
                 what: trNow('poids de skin (USD Skin Import / UsdSkel Character Import)', 'skin weights (USD Skin Import / UsdSkel Character Import)'), rename: false })
    }
    return out
  }
  if (preset === 'anim') {
    return [
      { usd: 'SkelAnimation.rotations', houdini: trNow('transform (joints animés)', 'transform (animated joints)'), what: 'rotations', rename: false },
      ...(opts.translate && opts.translate !== 'none'
        ? [{ usd: 'SkelAnimation.translations', houdini: 'P (joints)', what: 'translations', rename: false }]
        : []),
    ]
  }
  if (preset === 'camera') {
    return [
      { usd: trNow('Caméra (/cameras/<nom>)', 'Camera (/cameras/<name>)'), houdini: trNow('caméra LOP', 'camera LOP'), what: trNow('focale, apertures, clipping', 'focal length, apertures, clipping'), rename: false },
      { usd: 'xformOp:transform', houdini: 'transform', what: opts.animated === false ? 'position' : trNow('position animée', 'animated position'), rename: false },
    ]
  }
  if (preset === 'light') {
    return [
      { usd: trNow('UsdLux (/lights/<nom>)', 'UsdLux (/lights/<name>)'), houdini: 'light LOP', what: trNow('type, couleur, intensité, cône', 'type, color, intensity, cone'), rename: false },
      { usd: 'xformOp:transform', houdini: 'transform', what: opts.animated === false ? 'position' : trNow('position animée', 'animated position'), rename: false },
    ]
  }
  return [{ usd: 'material:binding', houdini: 'shop_materialpath', what: trNow('assignations', 'assignments'), rename: false }]
}
