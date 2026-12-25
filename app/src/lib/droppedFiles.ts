// Files and folders dropped from the Windows explorer, as disk paths.
import type { DragEvent } from 'react'

/** True while files of the computer are dragged over the page. */
export function carriesFiles(e: DragEvent): boolean {
  return e.dataTransfer.types.includes('Files')
}

/** Lets the page take the dragged files, copied and never moved from where they are. False when none is dragged. */
export function allowFileDrop(e: DragEvent): boolean {
  if (!carriesFiles(e)) return false
  e.preventDefault()
  e.dataTransfer.dropEffect = 'copy'
  return true
}

export interface Dropped {
  paths: string[]            // what was dropped, folders kept as folders; empty outside the FLUX app
  files: Promise<string[]>   // every file, the content of the folders included
}

export function droppedItems(e: DragEvent): Dropped {
  return { paths: pathsOf([...e.dataTransfer.files]), files: droppedFilePaths(e) }
}

/** Paths of every dropped file, the content of the folders included. */
export async function droppedFilePaths(e: DragEvent): Promise<string[]> {
  // The browser empties the drop once the handler returns: entries are taken before any wait.
  const entries = [...e.dataTransfer.items].map(item => item.webkitGetAsEntry()).filter(entry => entry !== null)
  const files = await Promise.all(entries.map(filesOf))
  return pathsOf(files.flat())
}

function pathsOf(files: File[]): string[] {
  const toPath = window.electronAPI?.pathForFile
  return toPath ? files.map(toPath).filter(Boolean) : []
}

async function filesOf(entry: FileSystemEntry): Promise<File[]> {
  if (entry.isFile) return [await fileOf(entry as FileSystemFileEntry)]
  const children = await childrenOf(entry as FileSystemDirectoryEntry)
  const files = await Promise.all(children.map(filesOf))
  return files.flat()
}

function fileOf(entry: FileSystemFileEntry): Promise<File> {
  return new Promise((resolve, reject) => entry.file(resolve, reject))
}

/** A folder reader gives its content in batches, an empty one meaning the end. */
async function childrenOf(folder: FileSystemDirectoryEntry): Promise<FileSystemEntry[]> {
  const reader = folder.createReader()
  const children: FileSystemEntry[] = []
  for (;;) {
    const batch = await new Promise<FileSystemEntry[]>((resolve, reject) => reader.readEntries(resolve, reject))
    if (!batch.length) return children
    children.push(...batch)
  }
}
