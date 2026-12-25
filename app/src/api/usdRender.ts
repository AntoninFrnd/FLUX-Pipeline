// usdRender.ts: how the shots are rendered, decided by the project, then the sequence, then the shot (/usd-render).

import { apiCall } from './client'

export type RenderLevel = 'project' | 'sequence' | 'shot'

/** Where a value is given: the project when both are empty. */
export interface RenderPlace { sequence: string; shot: string }

/** An image of the render, written in the same file as the others. */
export interface RenderAov { source: string; source_type: string; data_type: string; pixel_format: string }

export type RenderValue = string | number | boolean | [number, number] | RenderAov

export interface RenderChange { value: RenderValue; by: string; reason: string; at: string }

export interface ImageSettings {
  resolution: [number, number]
  samples: number
  engine: string
  motion_blur: boolean
  camera: string            // '' for the one that the shot assembles
  overscan: number          // percent of the image, on each side
}

export interface RenderChoices {
  settings: ImageSettings
  aovs: Record<string, RenderAov>
  changes: Record<RenderLevel, Record<string, RenderChange>>   // by setting, or by 'aov/<name>'
  standardAovs: string[]
  engines: string[]
  cameras: string[]         // those of the shot, empty at the other levels
}

function address(project: string, place: RenderPlace, params: Record<string, string> = {}): string {
  return `/usd-render/${encodeURIComponent(project)}?${new URLSearchParams({ ...place, ...params })}`
}

export const readRenderChoices = (project: string, place: RenderPlace) =>
  apiCall<RenderChoices>('GET', address(project, place))

export const chooseRenderValue = (project: string, place: RenderPlace, key: string, value: RenderValue, reason: string) =>
  apiCall<RenderChoices>('POST', address(project, place), { key, value, reason })

/** The levels above decide *key* again. */
export const releaseRenderValue = (project: string, place: RenderPlace, key: string) =>
  apiCall<RenderChoices>('DELETE', address(project, place, { key }))
