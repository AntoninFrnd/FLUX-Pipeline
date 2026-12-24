// Which characters and props of a shot are published, one USD animation each (pure, no React, no fetch).

import type { ShotElement } from '../api/client'

/** One node of the open scene that holds an asset, as the software lists them. */
export interface SceneInstance { node: string; label: string; instance: number }

/** One element of the shot. `node` is empty when the scene has none of its own: the selection is published. */
export interface PickableElement extends ShotElement { node: string; label: string }

/** Give each element of the breakdown its node: the second hero of the scene is hero02. */
export function findNodes(elements: ShotElement[], instances: Record<string, SceneInstance[]>): PickableElement[] {
  return elements.map(element => {
    const own = (instances[element.asset] ?? []).find(found =>
      element.name === `${element.asset}${String(found.instance).padStart(2, '0')}`)
    return { ...element, node: own?.node ?? '', label: own?.label ?? '' }
  })
}

/** Tick or untick an element. One selection is one element, so an element without a node is always alone. */
export function toggleElement(elements: PickableElement[], ticked: string[], name: string): string[] {
  if (ticked.includes(name)) return ticked.filter(other => other !== name)
  const isInScene = (wanted: string) => elements.some(element => element.name === wanted && element.node !== '')
  return isInScene(name) ? [...ticked.filter(isInScene), name] : [name]
}
