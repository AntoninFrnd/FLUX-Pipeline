// keyframe.ts — open pipeline videos in Keyframe Pro (retake 09).
//
// The backend (features/review/api.py, brick flux_review) picks the way in: the external API
// of a licensed Keyframe Pro (whole edit in one timeline + the other videos of
// the folder), else the command line (first video only, demo mode included).
// Here: one call, the toasts, and the last fallback when Keyframe is absent
// (the system player through Electron).

import { toast } from 'sonner'
import { api, type KeyframeOpenResult } from '../api/client'
import { trNow } from '../i18n'

export interface KeyframeItem {
  rel_path?: string     // project-relative file
  path?: string         // or absolute, inside the project
  label?: string        // shown as the source name in Keyframe
}

export async function openInKeyframe(project: string, items: KeyframeItem[], opts: {
  title?: string
  siblings?: boolean
  fallbackPath?: string   // absolute file for the system player when Keyframe is absent
} = {}): Promise<KeyframeOpenResult | null> {
  if (!project || items.length === 0) { toast.error(trNow('Aucune vidéo à ouvrir', 'No video to open')); return null }
  const pending = toast.loading(trNow('Ouverture dans Keyframe Pro…', 'Opening in Keyframe Pro…'))
  try {
    const res = await api.keyframeOpen(project, items, opts.title ?? 'FLUX', opts.siblings ?? true)
    const skipped = res.skipped.length
      ? trNow(` · ${res.skipped.length} ignorée${res.skipped.length > 1 ? 's' : ''} (${[...new Set(res.skipped.map(s => s.reason))].join(', ')})`, ` · ${res.skipped.length} skipped${res.skipped.length > 1 ? 's' : ''} (${[...new Set(res.skipped.map(s => s.reason))].join(', ')})`)
      : ''
    if (res.mode === 'api') {
      const sib = res.siblings ? trNow(` + ${res.siblings} du même dossier`, ` + ${res.siblings} from the same folder`) : ''
      toast.success(trNow(`Keyframe Pro : ${res.opened.length} vidéo${res.opened.length > 1 ? 's' : ''}${sib}${skipped}`, `Keyframe Pro: ${res.opened.length} video${res.opened.length > 1 ? 's' : ''}${sib}${skipped}`), { duration: 5000 })
    } else if (res.mode === 'cli') {
      toast.warning(trNow(`Keyframe ouvert en ligne de commande. ${res.message}${skipped}`, `Keyframe opened from the command line. ${res.message}${skipped}`), { duration: 9000 })
    } else if (res.code === 'not_installed' && opts.fallbackPath && window.electronAPI?.openPath) {
      await window.electronAPI.openPath(opts.fallbackPath)
      toast.warning(trNow(`${res.message} : ouvert dans le lecteur du système`, `${res.message}: opened in the system player`), { duration: 7000 })
    } else {
      toast.error(`${res.message}${skipped}`, { duration: 8000 })
    }
    return res
  } catch (e) {
    toast.error(`Keyframe Pro : ${e instanceof Error ? e.message : trNow('erreur d’ouverture', 'open error')}`)
    return null
  } finally {
    toast.dismiss(pending)
  }
}
