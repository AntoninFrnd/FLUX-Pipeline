// The characters and props of a shot that the Publisher can publish, and the ones the artist ticked.

import { useCallback, useEffect, useState } from 'react'
import { api } from '../../api/client'
import { readActiveInstancePort } from '../../hooks/useActiveInstances'
import { findNodes, toggleElement } from '../../lib/shotElements'
import type { PickableElement, SceneInstance } from '../../lib/shotElements'

export interface ShotElements {
  elements: PickableElement[]
  ticked: string[]
  isLoading: boolean
  /** Why the list could not be read, empty when it was. */
  error: string
  toggle: (name: string) => void
  setTicked: (names: string[]) => void
  reload: () => Promise<void>
}

/** Nothing is listed while a name is empty. With *inMaya* every element looks for its node in the open scene. */
export function useShotElements(project: string, sequence: string, shot: string, inMaya: boolean): ShotElements {
  const [elements, setElements] = useState<PickableElement[]>([])
  const [ticked, setTicked] = useState<string[]>([])
  const [isLoading, setIsLoading] = useState(false)
  const [error, setError] = useState('')

  const reload = useCallback(async () => {
    setError('')
    setElements([])
    setTicked([])
    if (!project || !sequence || !shot) return

    setIsLoading(true)
    try {
      const cast = await api.getShotElements(project, sequence, shot)
      const instances: Record<string, SceneInstance[]> = {}
      if (inMaya) {
        const port = readActiveInstancePort('Maya') ?? undefined
        for (const asset of new Set(cast.filter(element => !element.decor).map(element => element.asset))) {
          instances[asset] = (await api.getMayaCharacterInstances(asset, port)).items
        }
      }
      const found = findNodes(cast, instances)
      setElements(found)
      setTicked(found.filter(element => element.node).map(element => element.name))
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setIsLoading(false)
    }
  }, [project, sequence, shot, inMaya])

  useEffect(() => { void reload() }, [reload])

  const toggle = useCallback((name: string) => setTicked(names => toggleElement(elements, names, name)), [elements])
  return { elements, ticked, isLoading, error, toggle, setTicked, reload }
}
