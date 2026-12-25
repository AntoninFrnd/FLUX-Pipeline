// taskSoftware.ts - the software a task is worked in: the one of its files, else the usual one of its step.

import type { WorkSoftware } from '../api/client'

const SOFTWARE_OF_SCENE: Record<string, WorkSoftware> = {
  ma: 'maya', mb: 'maya', hip: 'houdini', hiplc: 'houdini', hipnc: 'houdini', blend: 'blender', zpr: 'zbrush', ztl: 'zbrush',
  spp: 'substance_painter', sbs: 'substance_designer', mra: 'mari', zprj: 'marvelous', nk: 'nuke', nknc: 'nuke',
  psd: 'photoshop', psb: 'photoshop',
}

// The steps that are not made in Maya, by the start of their name.
const SOFTWARE_OF_STEP: [RegExp, WorkSoftware][] = [
  [/^(c?fx|light|render|groom|look|shad|surf)/, 'houdini'],
  [/^comp/, 'nuke'],
  [/^(tex|paint)/, 'substance_painter'],
  [/^sculpt/, 'zbrush'],
]

/** The software a scene file belongs to; null for any other file. */
export function softwareOfScene(file: string): WorkSoftware | null {
  return SOFTWARE_OF_SCENE[(file.split('.').pop() ?? '').toLowerCase()] ?? null
}

/** *files*: the files of the task, newest first. A format several softwares read (usd, abc, fbx) decides nothing. */
export function softwareOfTask(step: string, files: string[]): WorkSoftware {
  for (const file of files) {
    const software = softwareOfScene(file)
    if (software) return software
  }
  return SOFTWARE_OF_STEP.find(([name]) => name.test(step.toLowerCase()))?.[1] ?? 'maya'
}
