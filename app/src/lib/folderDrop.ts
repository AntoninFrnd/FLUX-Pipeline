// folderDrop.ts - what a file dropped from Windows on a project folder becomes: a publish, a work scene, or a plain copy.

export interface FolderTokens {
  type: string
  name: string
  ep: string
  seq: string
  shot: string
  step: string
  task: string
  variant: string
}

export interface PublishPrefill {
  project: string
  mode: 'asset' | 'shot'
  sel: Record<string, string>
  files?: string[]
}

export type FolderDrop =
  | { kind: 'publish'; prefill: PublishPrefill }
  | { kind: 'work'; step: string; entity: 'asset' | 'shot'; type: string; name: string }
  | { kind: 'copy' }

/** *folder*: path of the folder in the project. *tokens*: what the project template reads in it. */
export function folderDrop(project: string, folder: string[], tokens: FolderTokens): FolderDrop {
  const { type, name, ep, seq, shot, step, task, variant } = tokens
  const entity = shot ? 'shot' : 'asset'
  const forReferences = folder.some(part => part.toLowerCase() === 'ref')
  if (forReferences || (!shot && !name)) return { kind: 'copy' }

  // assets/{type}/{name}/... and shots/[{ep}/]{seq}/{shot}/...
  const inside = folder.slice(ep ? 4 : 3)
  if (step || !inside.length) {
    const sel: Record<string, string> = shot ? { seq, shot, step, task, variant } : { type, name, step, task, variant }
    return { kind: 'publish', prefill: { project, mode: entity, sel } }
  }
  if (inside[0].toLowerCase() === 'work' && inside.length === 3) {
    return { kind: 'work', step: inside[2], entity, type: shot ? seq : type, name: shot || name }
  }
  return { kind: 'copy' }
}
