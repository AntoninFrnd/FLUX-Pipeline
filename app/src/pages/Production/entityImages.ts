// Images of the assets and shots: light thumbnails, and their export to a folder of the artist's choice.
import { toast } from 'sonner'
import { api, type ImageOwner } from '../../api/client'
import type { ProductionState } from '../../types'
import type { TrackingEntity } from './tracking'

/** Longest side of a stored thumbnail: sharp in the table and in its preview, a few tens of KB on disk. */
const THUMBNAIL_SIZE = 960
const WEBP_QUALITY = 0.85

/** *file* reduced to a WebP, or *file* itself when that is not smaller. A GIF keeps its animation. */
export async function lightThumbnail(file: File): Promise<File> {
  if (/\.gif$/i.test(file.name)) return file

  const image = await createImageBitmap(file)
  const scale = Math.min(1, THUMBNAIL_SIZE / Math.max(image.width, image.height))
  const canvas = new OffscreenCanvas(Math.round(image.width * scale), Math.round(image.height * scale))
  canvas.getContext('2d')?.drawImage(image, 0, 0, canvas.width, canvas.height)
  image.close()

  const webp = await canvas.convertToBlob({ type: 'image/webp', quality: WEBP_QUALITY })
  if (webp.size >= file.size) return file
  return new File([webp], file.name.replace(/\.[^.]+$/, '.webp'), { type: 'image/webp' })
}

/** Ask for a folder, copy the thumbnail and the references of *entities* in a new folder inside it. */
export async function exportImages(project: string, state: ProductionState, entities: TrackingEntity[], tr: (fr: string, en: string) => string): Promise<void> {
  const dest = await window.electronAPI?.openFolder()
  if (!dest) return

  try {
    const { count, folder } = await api.exportImages(project, entities.map(entity => imageOwner(state, entity)), dest)
    if (count) toast.success(tr(`Images copiées : ${count}, dans ${folder}`, `Images copied: ${count}, in ${folder}`))
    else toast(tr('Aucune image à exporter', 'No image to export'))
  } catch (e) {
    toast.error(e instanceof Error ? e.message : tr('Export impossible', 'Could not export'))
  }
}

function imageOwner(state: ProductionState, entity: TrackingEntity): ImageOwner {
  if ('type' in entity) return { id: entity.id, kind: 'asset', type: entity.type, name: entity.name }
  const sequence = state.sequences.find(item => item.id === entity.seq_id)
  return { id: entity.id, kind: 'shot', seq: sequence?.name ?? '', name: entity.name }
}
