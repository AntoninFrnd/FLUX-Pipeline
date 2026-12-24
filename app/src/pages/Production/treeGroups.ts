// Assets of the left tree: by type, then by the groups the team made inside a type.
import type { ProductionAsset, ProductionAssetGroup, ProductionState } from '../../types'
import { assetDisplayType } from './tableRows'

export interface TreeGroup {
  group: ProductionAssetGroup
  assets: ProductionAsset[]
}

export interface TreeType {
  type: string
  groups: TreeGroup[]
  /** Assets of the type that are in no group. */
  loose: ProductionAsset[]
  count: number
}

/** Types in the order of the project. A type with only an empty group shows too: a new group is visible at once. */
export function assetTreeTypes(state: ProductionState, typeCompare: (a: string, b: string) => number): TreeType[] {
  const assetTypes = state.assets.map(asset => assetDisplayType(asset.type))
  const groupTypes = state.asset_groups.map(group => assetDisplayType(group.type))
  const types = [...new Set([...assetTypes, ...groupTypes])].sort(typeCompare)
  return types.map(type => treeType(state, type))
}

function treeType(state: ProductionState, type: string): TreeType {
  const assets = state.assets.filter(asset => assetDisplayType(asset.type) === type).sort(byOrder)
  const groups = state.asset_groups.filter(group => assetDisplayType(group.type) === type).sort(byOrder)
  const groupIds = new Set(groups.map(group => group.id))

  return {
    type,
    groups: groups.map(group => ({ group, assets: assets.filter(asset => asset.group_id === group.id) })),
    loose: assets.filter(asset => !groupIds.has(asset.group_id ?? '')),
    count: assets.length,
  }
}

function byOrder(a: { order: number; name: string }, b: { order: number; name: string }): number {
  return a.order - b.order || a.name.localeCompare(b.name, undefined, { numeric: true })
}

/** File an asset in a group of *type*, or take it out (null). An asset never changes type here: that would rename it. */
export function moveToGroup(state: ProductionState, assetId: string, type: string, groupId: string | null): ProductionState {
  const asset = state.assets.find(item => item.id === assetId)
  if (!asset || assetDisplayType(asset.type) !== type) return state

  const moved = { ...asset, group_id: groupId }
  return { ...state, assets: state.assets.map(item => item.id === assetId ? moved : item) }
}
