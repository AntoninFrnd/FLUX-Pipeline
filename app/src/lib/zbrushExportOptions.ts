// zbrushExportOptions.ts — declarative per-format export option schema for ZBrush.
//
// Only what ZBrush can really be told from outside. OBJ and ZTL have no option: they
// write the active subtool and the whole tool. FBX options are the switches of the
// FBX ExportImport plugin.

import type { ExportOption } from './mayaExportOptions'

export type { ExportOption }

const FBX: ExportOption[] = [
  { key: 'scope', label: 'Subtools', type: 'enum', default: 'all', tier: 'common',
    choices: [
      { value: 'all',      label: 'All' },
      { value: 'visible',  label: 'Visible' },
      { value: 'selected', label: 'Selected' },
    ] },
  { key: 'smooth_normals', label: 'Normales lissées', labelEn: 'Smooth normals', type: 'bool', default: true, tier: 'advanced' },
  { key: 'triangles', label: 'En triangles', labelEn: 'Triangles', type: 'bool', default: false, tier: 'advanced' },
  { key: 'layers', label: 'Calques en blendshapes', labelEn: 'Layers as blendshapes', type: 'bool', default: false, tier: 'advanced' },
]

export function zbrushSchemaForExt(ext: string): ExportOption[] {
  return ext.toLowerCase() === '.fbx' ? FBX : []
}

// Build the default value map for a format.
export function defaultZbrushOptions(ext: string): Record<string, unknown> {
  const out: Record<string, unknown> = {}
  for (const o of zbrushSchemaForExt(ext)) out[o.key] = o.default
  return out
}
