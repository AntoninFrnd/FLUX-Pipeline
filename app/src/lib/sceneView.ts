// sceneView: show a USD file of the project in the 3D window, without opening Maya nor Houdini.

import { useEffect } from 'react'
import { toast } from 'sonner'
import { api } from '../api/client'
import { trNow } from '../i18n'

const USD_FILE = /\.usd[acz]?$/i

export function canSeeIn3d(file: string): boolean {
  return USD_FILE.test(file)
}

/** Build the 3D window while the button is on screen, so that the click shows the scene at once. */
export function usePreparedSceneView(wanted: boolean) {
  useEffect(() => {
    if (wanted) api.prepareSceneView().catch(() => undefined)
  }, [wanted])
}

export async function seeIn3d(project: string, file: string): Promise<void> {
  const opening = toast.loading(trNow('Ouverture de la vue 3D…', 'Opening the 3D view…'))
  try {
    await api.openSceneView(project, file)
    toast.dismiss(opening)
  } catch (e) {
    toast.error(e instanceof Error ? e.message : String(e), { id: opening })
  }
}
