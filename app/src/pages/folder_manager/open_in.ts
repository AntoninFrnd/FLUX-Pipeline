// "Import into" targets of a project file: every currently-CONNECTED DCC that can import
// it. One list for the Folder Manager (right click, double click) and for the ImportMenu
// of the other pages. FLUX never opens a scene, it imports it into the open one
// (the maintainer, 2026-12-23), so no save can be overwritten.

import { toast } from 'sonner'
import { api } from '../../api/client'
import type { LoadTargets } from '../../api/client'
import { readActiveInstancePort } from '../../hooks/useActiveInstances'
import type { DccStatusMap } from '../../types'
import { USD_EXTS, trNow } from './shared'

// Files a Houdini LOP loads directly (USD + Houdini's USD file format plugins).
const LOP_IMPORT_EXTS = new Set(['.usd', '.usda', '.usdc', '.usdz', '.abc', '.bgeo', '.sc', '.geo', '.obj',
                                 '.fbx', '.vdb', '.gltf', '.glb', '.ply', '.stl'])
const LOP_MODE_LABELS = { reference: 'Reference', payload: 'Payload', sublayer: 'Sublayer' } as const
type LopMode = keyof typeof LOP_MODE_LABELS

// What the import node of a SOP / OBJ network reads (backend houdini_import._EXT_MAP).
const HOUDINI_IMPORT_EXTS = new Set(['.usd', '.usda', '.usdc', '.usdz', '.abc', '.bgeo', '.sc', '.geo', '.obj',
                                     '.fbx', '.vdb', '.ply', '.stl'])
const HOUDINI_SCENE_EXTS = new Set(['.hip', '.hiplc', '.hipnc'])

const MAYA_IMPORT_EXTS = new Set(['.obj', '.fbx', '.ma', '.mb', '.abc', '.usd', '.usda', '.usdc', '.usdz'])

// Images become a Read, geometries a ReadGeo, a script is pasted (backend dcc/nuke/nuke_import.py). Photoshop opens raster files.
const NUKE_IMPORT_EXTS = new Set(['.exr', '.png', '.jpg', '.jpeg', '.tif', '.tiff', '.dpx', '.mov', '.mp4', '.psd', '.hdr', '.tga',
                                  '.nk', '.nknc', '.abc', '.fbx', '.obj', '.usd', '.usda', '.usdc', '.usdz'])
const PS_OPEN_EXTS     = new Set(['.psd', '.psb', '.png', '.jpg', '.jpeg', '.tif', '.tiff', '.bmp', '.gif'])
// Mirrors backend/dcc/bridge_import.py, which decides how each file comes in.
const IMAGE_EXTS = ['.exr', '.png', '.jpg', '.jpeg', '.tif', '.tiff', '.tga', '.hdr', '.psd']
const USD_MESH_EXTS = ['.usd', '.usda', '.usdc', '.usdz']
const BRIDGE_IMPORTS = [
  { soft: 'SubstanceP', software: 'substance_painter', label: 'Painter',
    exts: new Set(['.fbx', '.obj', '.abc', '.gltf', '.glb', '.ply', ...USD_MESH_EXTS, ...IMAGE_EXTS]) },
  { soft: 'SubstanceD', software: 'substance_designer', label: 'Designer',
    exts: new Set(['.fbx', '.obj', '.abc', ...USD_MESH_EXTS, ...IMAGE_EXTS]) },
  { soft: 'Mari', software: 'mari', label: 'Mari',
    exts: new Set(['.obj', '.abc', '.fbx', ...USD_MESH_EXTS, ...IMAGE_EXTS]) },
  { soft: 'ZBrush', software: 'zbrush', label: 'ZBrush',
    exts: new Set(['.obj', '.fbx', '.ply', '.ztl']) },
  { soft: 'Blender', software: 'blender', label: 'Blender',
    exts: new Set(['.blend', '.fbx', '.obj', '.abc', '.gltf', '.glb', '.ply', '.stl', '.vdb', ...USD_MESH_EXTS, ...IMAGE_EXTS]) },
]
// Marvelous import_api: meshes, its own project / garment / avatar / fabric files, DXF patterns.
const MARVELOUS_IMPORT_EXTS = new Set(['.obj', '.fbx', '.abc', '.glb', '.gltf', '.zprj', '.zpac', '.avt', '.zfab', '.dxf'])

const isOffline = (msg: string) => /urlopen|refused|connect|actively refused|WinError|répond pas/i.test(msg)
const errMsg = (e: unknown) => (e instanceof Error ? e.message : trNow('Erreur inconnue', 'Unknown error'))

async function importInHoudini(project: string, rel_path: string, name: string) {
  // DCC imports can take a while (big USD stages): keep a spinner toast until done.
  const id = toast.loading(trNow(`Import de ${name} dans Houdini…`, `Importing ${name} into Houdini…`))
  try {
    const tok = await api.getFluxTokensFromPath(project, rel_path)
    // Entity keys read from the path (ADR 0097 template), version of the file or live.
    const res = await api.createFluxImporterNode({
      project, ...tok, version: tok.version || 'live',
      rel_path,   // exact file selected → used to re-path a selected node
    })
    // Node is created but resolve can still find nothing (asset missing for these
    // tokens, or FLUX unreachable from Houdini) — warn instead of a false success.
    if (res.result?.mode === 'lop_present') {
      toast.info(trNow(`${name} est déjà dans ${res.result.node_path}`, `${name} is already in ${res.result.node_path}`), { id })
    } else if (res.result?.mode === 'replaced') {
      toast.success(trNow(`${name} : path mis à jour sur le node sélectionné`, `${name}: path updated on the selected node`), { id })
    } else if (res.result?.is_empty) {
      toast.warning(trNow(`${name} est importé mais vide : ce fichier complète un asset ou un plan. Importe l'USD de l'asset ou du plan.`, `${name} is imported but empty: this file completes an asset or a shot. Import the USD of the asset or the shot.`), { id, duration: 10000 })
    } else if (res.result?.resolved_path) {
      toast.success(trNow(`${name} importé dans Houdini`, `${name} imported into Houdini`), { id })
    } else {
      toast.warning(trNow(`Node créé mais fichier non résolu pour ${name} : clique ↺ Resolve dans le node`, `Node created but file not resolved for ${name}: click ↺ Resolve in the node`), { id })
    }
  } catch (e) {
    const msg = errMsg(e)
    toast.error(isOffline(msg)
      ? trNow('Houdini non connecté : lance le serveur FLUX dans Houdini', 'Houdini not connected: start the FLUX server in Houdini')
      : trNow(`Import Houdini échoué : ${msg}`, `Houdini import failed: ${msg}`), { id })
  }
}

/** Merge a .hip into the open Houdini scene, which keeps its name and its unsaved work. */
export async function importSceneInHoudini(project: string, rel_path: string, name: string, acceptLicense = false): Promise<void> {
  const id = toast.loading(trNow(`Import de ${name} dans la scène Houdini ouverte…`, `Importing ${name} into the open Houdini scene…`))
  try {
    const scene = (await api.importSceneInHoudini(project, rel_path, acceptLicense)).result
    if (scene.needs_license_confirmation) {
      toast.dismiss(id)
      const agreed = window.confirm(trNow(
        `${name} est une scène ${scene.license} (licence limitée).\nL'importer passe tout ce Houdini en ${scene.license} : la scène ouverte sera enregistrée avec cette licence, sans retour possible.\n\nImporter quand même ?`,
        `${name} is a ${scene.license} scene (limited license).\nImporting it turns this whole Houdini into ${scene.license}: the open scene will be saved with that license, with no way back.\n\nImport anyway?`))
      if (agreed) await importSceneInHoudini(project, rel_path, name, true)
      return
    }
    if (scene.license_changed) {
      toast.warning(trNow(`${name} importé : ce Houdini est maintenant en licence ${scene.license}`, `${name} imported: this Houdini now runs as ${scene.license}`), { id, duration: 10000 })
    } else if (scene.warning) {
      toast.warning(trNow(`${name} importé, Houdini signale : ${scene.warning}`, `${name} imported, Houdini reports: ${scene.warning}`), { id, duration: 10000 })
    } else {
      toast.success(trNow(`${name} importé dans la scène Houdini ouverte`, `${name} imported into the open Houdini scene`), { id })
    }
  } catch (e) {
    const msg = errMsg(e)
    toast.error(isOffline(msg)
      ? trNow('Houdini non connecté : lance Houdini depuis FLUX puis réessaie', 'Houdini not connected: launch Houdini from FLUX then try again')
      : trNow(`Import Houdini échoué : ${msg}`, `Houdini import failed: ${msg}`), { id })
  }
}

async function importHoudiniLop(project: string, rel_path: string, name: string, mode: LopMode) {
  const label = LOP_MODE_LABELS[mode]
  const id = toast.loading(trNow(`${label} de ${name} dans Houdini…`, `${label} of ${name} in Houdini…`))
  try {
    const res = await api.houdiniImportLop(project, rel_path, mode)
    const r = res.result
    if (r?.mode === 'lop_present') {
      toast.info(trNow(`${name} est déjà dans ${r.node_path} (entrée ${r.entry})`, `${name} is already in ${r.node_path} (entry ${r.entry})`), { id })
      return
    }
    const added = r?.mode?.endsWith('_added')
    toast.success(added
      ? trNow(`${name} ajouté à ${r?.node_path} (entrée ${r?.entry})`, `${name} added to ${r?.node_path} (entry ${r?.entry})`)
      : trNow(`${name} : ${label} LOP créé (${r?.node_path})`, `${name}: ${label} LOP created (${r?.node_path})`), { id })
  } catch (e) {
    const msg = errMsg(e)
    toast.error(isOffline(msg)
      ? trNow('Houdini non connecté : lance le serveur FLUX dans Houdini', 'Houdini not connected: start the FLUX server in Houdini')
      : trNow(`Import LOP échoué : ${msg}`, `LOP import failed: ${msg}`), { id })
  }
}

async function importInMaya(project: string, rel_path: string, name: string, mode: 'import' | 'proxy' | 'reference' = 'import') {
  const id = toast.loading(trNow(`Import de ${name} dans Maya…`, `Importing ${name} into Maya…`))
  try {
    await api.importFileInMaya(project, rel_path, readActiveInstancePort('Maya') ?? undefined, mode)
    toast.success(trNow(`${name} importé dans Maya`, `${name} imported into Maya`), { id })
  } catch (e) {
    const msg = errMsg(e)
    toast.error(isOffline(msg)
      ? trNow('Maya non connecté : ouvre Maya avec le bridge FLUX actif (commandPort 7001)', 'Maya not connected: open Maya with the FLUX bridge active (commandPort 7001)')
      : trNow(`Import Maya échoué : ${msg}`, `Maya import failed: ${msg}`), { id })
  }
}

async function importInNuke(project: string, rel_path: string, name: string) {
  const id = toast.loading(trNow(`Import de ${name} dans Nuke…`, `Importing ${name} into Nuke…`))
  try {
    await api.nukeImportPath(project, rel_path)
    toast.success(trNow(`${name} importé dans Nuke`, `${name} imported into Nuke`), { id })
  } catch (e) {
    toast.error(trNow(`Import Nuke échoué : ${errMsg(e)}`, `Nuke import failed: ${errMsg(e)}`), { id })
  }
}

async function importInBridge(project: string, rel_path: string, name: string, software: string, label: string) {
  const id = toast.loading(trNow(`Import de ${name} dans ${label}…`, `Importing ${name} into ${label}…`))
  try {
    await api.importInBridge(project, rel_path, software)
    toast.success(trNow(`${name} importé dans ${label}`, `${name} imported into ${label}`), { id })
  } catch (e) {
    toast.error(trNow(`Import ${label} échoué : ${errMsg(e)}`, `${label} import failed: ${errMsg(e)}`), { id })
  }
}

async function importInMarvelous(project: string, rel_path: string, name: string) {
  const id = toast.loading(trNow(`Import de ${name} dans Marvelous…`, `Importing ${name} into Marvelous…`))
  try {
    await api.importInMarvelous(project, rel_path)
    toast.success(trNow(`${name} importé dans Marvelous`, `${name} imported into Marvelous`), { id })
  } catch (e) {
    toast.error(trNow(`Import Marvelous échoué : ${errMsg(e)}`, `Marvelous import failed: ${errMsg(e)}`), { id })
  }
}

async function openInPhotoshop(project: string, rel_path: string, name: string) {
  const id = toast.loading(trNow(`Ouverture de ${name} dans Photoshop…`, `Opening ${name} in Photoshop…`))
  try {
    await api.photoshopOpen(project, rel_path)
    toast.success(trNow(`${name} ouvert dans Photoshop`, `${name} opened in Photoshop`), { id })
  } catch (e) {
    toast.error(trNow(`Ouverture Photoshop échouée : ${errMsg(e)}`, `Photoshop open failed: ${errMsg(e)}`), { id })
  }
}

export interface ImportTarget { soft: string; label: string; run: () => void }

/** Extension of *name* in lower case, with its dot. */
export const fileExt = (name: string) => '.' + (name.split('.').pop() ?? '').toLowerCase()

/** Targets of one file, the usual one of each software first. *loadTargets*: what the pipeline loads for a USD file. */
export function importTargets({ project, rel, dccStatus, loadTargets }: {
  project:     string
  rel:         string   // project-relative file path
  dccStatus:   DccStatusMap
  loadTargets: LoadTargets | null
}): ImportTarget[] {
  const name = rel.split('/').pop() || rel
  // A .link names the version in use: it is offered like the file it names.
  const ext = fileExt(name.replace(/\.link$/, ''))
  const connected = (soft: string) => !!dccStatus[soft]?.connected
  const targets: ImportTarget[] = []
  const add = (soft: string, label: string, run: () => Promise<void>) => targets.push({ soft, label, run: () => void run() })

  // Houdini LOP: this exact file as Reference / Payload / Sublayer, into the
  // selected LOP of that kind or a new one (any USD-readable format).
  const addLops = () => {
    if (!connected('Houdini') || !LOP_IMPORT_EXTS.has(ext)) return
    for (const mode of Object.keys(LOP_MODE_LABELS) as LopMode[]) {
      add('Houdini', `Houdini LOP : ${LOP_MODE_LABELS[mode]}`, () => importHoudiniLop(project, rel, name, mode))
    }
  }

  const addBridges = (path: string) => {
    for (const bridge of BRIDGE_IMPORTS) {
      if (!connected(bridge.soft) || !bridge.exts.has(ext)) continue
      add(bridge.soft, bridge.label, () => importInBridge(project, path, name, bridge.software, bridge.label))
    }
  }

  // V4 (ADR 0019 points 5 and 7): a USD file loads what the pipeline loads (the asset,
  // the decor or the shot), the department layer alone comes second.
  if (USD_EXTS.has(ext) && loadTargets) {
    for (const t of loadTargets.targets) {
      const what = t.primary ? t.label : trNow('couche seule', 'layer only')
      if (connected('Houdini')) add('Houdini', `Houdini : ${what}`, () => importInHoudini(project, t.rel_path, name))
      if (connected('Maya')) {
        add('Maya', trNow(`Maya : ${what} (aplati)`, `Maya: ${what} (flattened)`), () => importInMaya(project, t.rel_path, name))
        if (t.primary) add('Maya', trNow(`Maya : ${what} (référence)`, `Maya: ${what} (reference)`), () => importInMaya(project, t.rel_path, name, 'reference'))
        if (t.primary) add('Maya', trNow(`Maya : ${what} (proxy USD, variantes)`, `Maya: ${what} (USD proxy, variants)`), () => importInMaya(project, t.rel_path, name, 'proxy'))
      }
    }
    addLops()
    addBridges(loadTargets.targets.find(t => t.primary)?.rel_path ?? rel)
    return targets
  }

  if (connected('Houdini') && HOUDINI_SCENE_EXTS.has(ext)) add('Houdini', 'Houdini', () => importSceneInHoudini(project, rel, name))
  if (connected('Houdini') && HOUDINI_IMPORT_EXTS.has(ext)) add('Houdini', 'Houdini', () => importInHoudini(project, rel, name))
  addLops()
  if (connected('Maya') && MAYA_IMPORT_EXTS.has(ext)) {
    add('Maya', 'Maya', () => importInMaya(project, rel, name))
    add('Maya', trNow('Maya : Référence', 'Maya: Reference'), () => importInMaya(project, rel, name, 'reference'))
  }
  if (connected('Nuke') && NUKE_IMPORT_EXTS.has(ext)) add('Nuke', 'Nuke', () => importInNuke(project, rel, name))
  if (connected('Marvelous') && MARVELOUS_IMPORT_EXTS.has(ext)) add('Marvelous', 'Marvelous', () => importInMarvelous(project, rel, name))
  addBridges(rel)
  // Photoshop is external COM (no scan entry); offer it for raster/PSD files.
  if (PS_OPEN_EXTS.has(ext)) add('Photoshop', 'Photoshop', () => openInPhotoshop(project, rel, name))
  return targets
}

/** What a double click does: import when one software can take the file, "choose" when several can. */
export function doubleClickTarget(targets: ImportTarget[]): ImportTarget | 'choose' | null {
  if (!targets.length) return null
  return targets.every(t => t.soft === targets[0].soft) ? targets[0] : 'choose'
}
