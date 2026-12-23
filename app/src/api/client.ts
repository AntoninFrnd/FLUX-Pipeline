// client.ts — HTTP client vers FastAPI Python backend (127.0.0.1:8765).

import { toast } from 'sonner'
import type { ProfileResponse } from '../lib/profile'
import type {
  ActionFormResponse,
  CalendarItem,
  CalendarPublish,
  ActionPreviewResponse,
  ActivityEvent,
  PipeInfo,
  FollowedShot,
  ChatMention,
  ChatMessage,
  FileEntry,
  HoudiniPublishPayload,
  HoudiniPublishResult,
  HoudiniState,
  Preset,
  ProductionComment,
  ProductionPayload,
  ProductionState,
  PublishPayload,
  PublishDestination,
  PublishResult,
  Settings,
  ZBrushPublishPayload,
  ZBrushPublishResult,
} from '../types'
import { trNow } from '../i18n'

export const BASE_URL = 'http://127.0.0.1:8765'

export interface UserProfile {
  id: string; first_name: string; last_name: string; has_password: boolean
  free_entry?: boolean  // opens without its password here (own account, supervisor of the active project)
}

export interface WorkspacesInfo {
  active: string | null
  workspaces: { path: string; exists: boolean; active: boolean }[]
}

export interface LogRecord {
  id:      number
  ts:      number
  levelno: number
  level:   string
  logger:  string
  msg:     string
}

// missing_version: the version the project asks for is not on this PC, nothing was started.
export type LaunchResult = { dcc: string; launched: boolean; missing_version?: string; installed?: string[] }

export async function apiCall<T>(
  method: 'GET' | 'POST' | 'PUT' | 'DELETE' | 'PATCH',
  endpoint: string,
  body?: unknown,
  timeoutMs?: number,   // optional: fail fast instead of hanging on a wedged backend
): Promise<T> {
  let signal: AbortSignal | undefined
  let timer: ReturnType<typeof setTimeout> | undefined
  if (timeoutMs) {
    const controller = new AbortController()
    signal = controller.signal
    timer = setTimeout(() => controller.abort(), timeoutMs)
  }

  let response: Response
  try {
    response = await fetch(`${BASE_URL}${endpoint}`, {
      method,
      headers: { 'Content-Type': 'application/json' },
      body: body !== undefined ? JSON.stringify(body) : undefined,
      signal,
    })
  } catch (e) {
    if ((e as { name?: string })?.name === 'AbortError') {
      throw new Error(trNow(`Backend injoignable (timeout ${timeoutMs}ms sur ${endpoint})`, `Backend unreachable (timeout ${timeoutMs} ms on ${endpoint})`))
    }
    throw e
  } finally {
    if (timer) clearTimeout(timer)
  }

  if (!response.ok) {
    let detail: unknown = `HTTP ${response.status}`
    try {
      const err = await response.json()
      detail = err.detail ?? detail
    } catch {}
    // Object details ({message, ...} of the /flows routes) keep their fields on the error.
    const message = typeof detail === 'string' ? detail
      : (detail as { message?: string } | null)?.message ?? JSON.stringify(detail)
    throw Object.assign(new Error(message), { status: response.status, detail })
  }

  return response.json() as Promise<T>
}

// ── Conditional GET (ETag / 304) ────────────────────────────────────────────────

export interface Conditional<T> {
  /** true when the server answered 304 — `data` is absent, keep prior state. */
  notModified: boolean
  data?: T
  /** ETag to echo back on the next request (unchanged on 304). */
  etag?: string
}

// GET that participates in conditional requests: sends If-None-Match when an
// ETag is known and reports 304 instead of throwing (304 is not `response.ok`).
async function apiGetConditional<T>(endpoint: string, etag?: string): Promise<Conditional<T>> {
  const headers: Record<string, string> = {}
  if (etag) headers['If-None-Match'] = etag

  const response = await fetch(`${BASE_URL}${endpoint}`, { method: 'GET', headers })

  if (response.status === 304) return { notModified: true, etag }

  if (!response.ok) {
    let detail = `HTTP ${response.status}`
    try {
      const err = await response.json()
      detail = err.detail ?? detail
    } catch {}
    throw new Error(detail)
  }

  const newEtag = response.headers.get('ETag') ?? undefined
  const data = (await response.json()) as T
  return { notModified: false, data, etag: newEtag }
}

// ── Production optimistic concurrency ───────────────────────────────────────────
// The version travels with the loaded document under a symbol key: object spreads
// ({ ...prev }) keep it, JSON.stringify never sends it, and a GET made elsewhere
// cannot move the version of a copy that is still being edited.
const REVISION = Symbol('productionRevision')

interface ProductionRevision {
  version: string
  /** JSON of the document as last loaded / saved: tells a user edit from an echo save. */
  synced: string
  queue: Promise<unknown>
}

type TrackedProduction = ProductionState & { [REVISION]?: ProductionRevision }

function trackProduction(production: ProductionState, version?: string): void {
  if (!version) return
  const revision: ProductionRevision = { version, synced: JSON.stringify(production), queue: Promise.resolve() }
  ;(production as TrackedProduction)[REVISION] = revision
}

function saveProduction(project: string, production: ProductionState) {
  const revision = (production as TrackedProduction)[REVISION]
  const send = async () => {
    const sent = JSON.stringify(production)
    try {
      const result = await apiCall<{ success: boolean; production_version?: string
                                     synced?: Record<string, number>; locked_kept?: string[] }>(
        'PUT', `/production/${encodeURIComponent(project)}`, { production, base_version: revision?.version })
      if (revision && result.production_version) {
        revision.version = result.production_version
        revision.synced = sent
      }
      return result
    } catch (error) {
      if (revision && (error as { status?: number }).status === 409) {
        // No message for an unchanged copy (the save that follows every load).
        if (sent !== revision.synced) {
          toast.warning(trNow('Production modifiée ailleurs (Discord ou autre fenêtre). Vos derniers changements ', 'Production changed elsewhere (Discord or another window). Your latest changes ')
            + trNow('ne sont pas enregistrés : la page est rechargée, refaites-les.', 'were not saved: the page is reloaded, redo them.'),
            { id: 'production-stale', duration: 15000 })
        }
        window.dispatchEvent(new Event('flux:refresh'))
      }
      throw error
    }
  }
  if (!revision) return send()
  // One save at a time per loaded copy, else our own previous save looks like a conflict.
  const next = revision.queue.then(send, send)
  revision.queue = next.catch(() => {})
  return next
}

// ── Settings ──────────────────────────────────────────────────────────────────

// An export preset of the open Painter, with the output maps it writes (fileName = id).
export interface PainterPreset { name: string; url: string; maps: { id: string; label: string }[] }
// A channel of the texture sets' stacks (coat, anisotropy, user...): id = Painter export name.
export interface PainterChannel { id: string; label: string; gray: boolean }
// Substance Designer: the open packages, their graphs and each graph's outputs.
export interface DesignerGraph { id: string; current?: boolean; outputs: { id: string; label: string }[] }
export interface DesignerPackage { path: string; name: string; graphs: DesignerGraph[] }

// Houdini backups / autosave copies to delete (brick flux_work, services/backup_cleaner.py, ADR 0092).
export interface HoudiniBackupItem {
  id: string; where: 'projet' | 'autosave'; scene: string; name: string; path: string
  size: number; mtime: number; age_days: number
}
export interface HoudiniBackupScan { enabled: boolean; days: number; items: HoudiniBackupItem[]; kept: number; total_size: number }

// One DCC of "Installer tous les bridges" (brick flux_launcher, services/bridges.py).
export interface BridgeInstallResult { dcc: string; status: 'ok' | 'skip' | 'error'; message: string }

// The manual as HTML, for the Settings > Doc iframe (the Electron main process adds
// the X-Flux-Token header to every request to the backend, frames included).
export const MANUAL_URL = `${BASE_URL}/system/manual`
export const FLOWS_MANUAL_URL = `${BASE_URL}/system/manual?doc=flows`

// Tractor farm render (brick flux_render, routers/render.py).
export interface RenderSettings {
  tractor_project: string; priority: number; maxactive: number; chunk_size: number
  max_task_minutes: number; retry_exit_codes: number[]   // per render chunk: kill past N min (0 = none), retry on codes
  renderer: 'karma' | 'renderman'; freeze_by_default: boolean
  // scheduled job: freeze on the blade when it starts, or at submit
  freeze_when: RenderFreezeWhen; houdini_path: string
  schedule: { enabled: boolean; start: string; end: string; kill_at_end: boolean }
  service_karma: string; service_renderman: string; envkeys: string[]
  husk_path: string; bridge_python: string; bridge_script: string; engine: string; engine_user: string; dry_run: boolean
  engine_config_dir: string   // network folder of the engine limits.config (environment screen only)
  denoise_path: string; denoise_crossframe: boolean   // RenderMan denoise_batch on the blades
  // percent 0 = off; of = alive blades or blades free right now
  job_share: RenderShare; team_cap: RenderShare
  host_groups: Record<string, string[]>; exclude_hosts: string[]
}
// farm_teams / team_warning: Shares of the engine limits.config (read only, Tractor balances the teams itself)
export interface RenderSettingsResponse {
  settings: RenderSettings; warning: string | null; farm_teams?: string[]; team_warning?: string | null
  farm_shares?: Record<string, RenderShareRule> | null   // husk Shares, "default" = every other project
}
export interface RenderEnvUnlock { phrase: string; password: string }
export interface RenderShareRule { nominal: number | null; cap: number | null }   // 0..1 (school limits.config)
export interface RenderEnvState {
  engine: string; config_dir: string; folder_ok: boolean; folder_error: string | null
  engine_shares: Record<string, Record<string, RenderShareRule>> | null   // per limit tag (husk, prman...)
}
// Last launch form of the artist (backend <project>/_flux_setup/render_last/<user>.json).
export interface RenderLastForm {
  source: 'shot' | 'usd'; seq: string; shot: string; usd_path: string; renderer: 'karma' | 'renderman'
  freeze: boolean; limit_job: boolean; share_percent: number; share_of: RenderShareBase
  target: 'any' | 'pick'; hosts: string[]; groups: string[]; freeze_when?: RenderFreezeWhen
  denoise?: boolean; denoise_crossframe?: boolean
}
export type RenderShareBase = 'alive' | 'free'
export type RenderFreezeWhen = 'start' | 'submit'
export interface RenderShare { percent: number; of: RenderShareBase }
export interface RenderShot { seq: string; shot: string; frame_start: number | null; frame_end: number | null; has_stage: boolean }
export interface RenderSubmitResult {
  dry_run: boolean; jid?: number | null; files: { alf: string; json: string }; title: string
  output: string; usd: string; frozen: boolean; frames: string; warnings: string[]; priority_warning?: string | null
  start_at: string; service: string; maxactive: number; freeze_when?: RenderFreezeWhen
  denoise?: string | null   // folder of the denoised frames, when asked
}
export interface RenderJob {
  jid: number; title: string; user: string; projects?: string[] | string; priority?: number; maxactive?: number
  numTasks: number; numDone: number; numError: number; numActive: number
  numBlocked?: number; numReady?: number
  spooltime?: string | number; stoptime?: string; pausetime?: string; comment?: string; metadata?: unknown
  // user = Tractor owner (the shared school login); flux_user = who spooled it from FLUX ('' otherwise)
  flux_user?: string
  state?: 'active' | 'error' | 'done' | 'paused' | 'waiting' | 'deleted'
  percent?: number   // done tasks + progress of the running ones (husk ALF_PROGRESS), 0-100
}
export interface RenderTask { jid: number; tid: number; title: string; state: string; service?: string; progress?: number | null }
export type RenderJobScope = 'all' | 'team' | 'mine'
// Job menu of the Tractor Dashboard (backend tractor_bridge.JOB_ACTIONS); only on the user's FLUX jobs.
export type RenderJobAction = 'kill' | 'retry' | 'pause' | 'resume' | 'skip_errors' | 'restart' | 'archive'
  | 'restore' | 'lock' | 'unlock' | 'shuffle_top'
export interface RenderExitCode {
  code: number; count: number; last_seen: string; last_title: string; label: string; active: boolean; proposed: boolean
}
export type RenderBladeState = 'free' | 'busy' | 'nimby' | 'offline'
export interface RenderBlade {
  name: string; state: RenderBladeState; room: string; slots: number; nimby: string
  job: number | null; project: string | null; heartbeat: string
}
export interface RenderFarm {
  blades: RenderBlade[]; active_by_project: Record<string, number>
  counts: Record<RenderBladeState | 'alive', number>; rooms: Record<string, string[]>
  host_groups: Record<string, string[]>; exclude_hosts: string[]; host_targeting_verified: boolean
  schedule: { enabled: boolean; start: string; end: string; kill_at_end: boolean }
  tractor_project: string; dry_run?: boolean
}

export type WorkSoftware = 'maya' | 'houdini'

/** The asset (type, name) or the shot (seq, shot) a folder is made in. */
export interface TaskFolderEntity { type?: string; name?: string; seq?: string; shot?: string }

/** A task whose scenes are versioned: asset (type, name), shot (seq, shot) or sequence (seq). */
export interface WorkTask { project: string; task: string; type?: string; name?: string; seq?: string; shot?: string }

export interface WorkVersion {
  software: WorkSoftware; version: string; scene: string; author?: string; date?: string; comment?: string
}

/** What could surprise the artist before their open scene becomes a version. */
export type WorkQuestion =
  | { kind: 'locked'; author: string; since: string }
  | { kind: 'other_scene'; scene: string; latest: string | null }
  | { kind: 'newer_version'; loaded: string; latest: string }

export const api = {
  // Settings
  getSettings: () =>
    apiCall<Settings>('GET', '/settings', undefined, 10000),   // fail fast on a wedged backend

  // Existing artist: username (+ password if it has one). New artist: first_name + last_name
  // (the identifier is computed server side).
  initFirstLaunch: (workspace: string, username: string, extra?: {
    first_name?: string; last_name?: string; password?: string; remember?: boolean
  }) =>
    apiCall<{ success: boolean; username?: string }>('POST', '/settings/init', { workspace, username, ...extra }),

  updateSettings: (patch: Partial<{
    theme_bg: string; theme_surface: string; theme_fg: string; theme_accent: string
    last_project: string; dcc_path: Record<string, string>
    username: string; workspace: string; language: 'fr' | 'en'
    log_colors: Record<string, string>
    password: string; remember: boolean   // with username: switching to a protected artist
  }>) => apiCall<{ success: boolean }>('PUT', '/settings', patch),

  // Known FLUX directories on this machine; exactly one is active (activate it with
  // updateSettings({ workspace })).
  listWorkspaces: () =>
    apiCall<WorkspacesInfo>('GET', '/settings/workspaces'),

  addWorkspace: (path: string) =>
    apiCall<WorkspacesInfo>('POST', '/settings/workspaces', { path }),

  removeWorkspace: (path: string) =>
    apiCall<WorkspacesInfo>('POST', '/settings/workspaces/remove', { path }),

  // `project`: only the artists on it.
  listUsers: (project?: string) =>
    apiCall<{ users: string[] }>('GET', '/settings/users' + (project ? `?project=${encodeURIComponent(project)}` : '')),

  // `project` is required to rename ANOTHER artist (lead) and to delete one (supervisor).
  renameUser: (old: string, next: string, project?: string) =>
    apiCall<{ success: boolean; message: string }>('PUT', '/settings/users/rename', { old, new: next, project }),

  // Rename from first / last name (ADR 0079): identifier from the initials, empty last name = first name alone.
  previewRename: (old: string, first_name: string, last_name: string) =>
    apiCall<{ id: string }>('POST', '/settings/users/rename-preview', { old, first_name, last_name }),
  renameUserByName: (old: string, first_name: string, last_name: string, project?: string) =>
    apiCall<{ success: boolean; id: string; message: string }>('PUT', '/settings/users/rename-by-name', { old, first_name, last_name, project }),

  deleteUser: (name: string, project?: string) =>
    apiCall<{ success: boolean; message: string }>(
      'DELETE', `/settings/users/${encodeURIComponent(name)}` + (project ? `?project=${encodeURIComponent(project)}` : '')),

  // Artist accounts: names + optional password
  listUserProfiles: () =>
    apiCall<{ profiles: UserProfile[] }>('GET', '/settings/users/profiles'),

  // First launch: the artists of the chosen directory (no active root yet).
  listUserProfilesAt: (path: string) =>
    apiCall<{ profiles: UserProfile[] }>('POST', '/settings/users/profiles-at', { path }),

  previewUserId: (first_name: string, last_name: string) =>
    apiCall<{ id: string }>('POST', '/settings/users/id-preview', { first_name, last_name }),

  createUser: (body: { first_name: string; last_name: string; password?: string; remember?: boolean; switch?: boolean }) =>
    apiCall<{ id: string }>('POST', '/settings/users', body),

  getOwnProfile: () =>
    apiCall<UserProfile>('GET', '/settings/user/profile'),

  setOwnProfile: (first_name: string, last_name: string) =>
    apiCall<UserProfile>('PUT', '/settings/user/profile', { first_name, last_name }),

  // current required when a password is set; empty / missing `next` removes the password
  setOwnPassword: (current: string | undefined, next: string | undefined) =>
    apiCall<{ has_password: boolean }>('PUT', '/settings/user/password', { current, new: next }),

  resetUserPassword: (name: string, project: string) =>
    apiCall<{ success: boolean }>('POST', `/settings/users/${encodeURIComponent(name)}/reset-password`, { project }),

  // Per-user data blob (favorites / recents / archived …) — stored on the Flux drive
  getUserData: () =>
    apiCall<Record<string, unknown>>('GET', '/settings/user-data'),

  setUserData: (patch: Record<string, unknown>) =>
    apiCall<Record<string, unknown>>('PUT', '/settings/user-data', patch),

  // Per-user enabled DCCs (null = all enabled)
  getEnabledDccs: () =>
    apiCall<{ known: string[]; enabled: string[] | null }>('GET', '/settings/enabled-dccs'),

  setEnabledDccs: (enabled: string[] | null) =>
    apiCall<{ known: string[]; enabled: string[] | null }>('PUT', '/settings/enabled-dccs', { enabled }),

  // Display data of the FLUX keys (labels, colors, order). Cached by hooks/useProfile.
  getProfile: (project?: string) =>
    apiCall<ProfileResponse>('GET', project ? `/profile?project=${encodeURIComponent(project)}` : '/profile', undefined, 10000),

  // Provider of each contract for a project (pipe.yaml). native=false -> read-only view.
  getPipe: (project: string) =>
    apiCall<PipeInfo>('GET', `/pipe/${encodeURIComponent(project)}`, undefined, 10000),

  // DCC
  findDccExe: (dcc: string) =>
    apiCall<{ dcc: string; path: string | null; found: boolean }>('GET', `/dcc/find/${dcc}`),

  // version: for this launch only, instead of the one the project asks for.
  launchDcc: (dcc: string, version?: string) =>
    apiCall<LaunchResult>('POST', '/dcc/launch', { dcc, version }),

  pingDcc: (dcc: string) =>
    apiCall<{ connected: boolean; version: string | null; busy?: boolean; publishing?: boolean }>('GET', `/dcc/${dcc}/ping`),

  // Photoshop (COM, no in-app plugin): actionable state + library bootstrap.
  photoshopStatus: () =>
    apiCall<{ reason: 'ok' | 'lib_missing' | 'not_running'; lib_installed: boolean; connected: boolean; version: string | null; error: string | null }>(
      'GET', '/dcc/photoshop/status'),

  photoshopInstall: () =>
    apiCall<{ ok: boolean; already: boolean; installed: boolean; frozen: boolean; message: string }>(
      'POST', '/dcc/photoshop/install'),

  // Settings > User: install the FLUX bridge of every DCC detected on this machine.
  installAllBridges: () =>
    apiCall<{ results: BridgeInstallResult[] }>('POST', '/dcc/bridges/install-all', undefined, 180000),

  // Settings > Doc: where the manual lives (FLUX_DOC copy, else the bundled one).
  getManualInfo: () =>
    apiCall<{ path: string; flows_path: string; doc_dir: string }>('GET', '/system/manual-info'),

  photoshopOpen: (project_name: string, rel_path: string) =>
    apiCall<{ ok: boolean; error: string | null }>('POST', '/dcc/photoshop/open', { project_name, rel_path }),

  // Create a Read node in Nuke from a project-relative file (Folder Manager).
  nukeImportPath: (project_name: string, rel_path: string) =>
    apiCall<{ ok: boolean; node: string; path: string }>('POST', '/dcc/nuke/import_path', { project_name, rel_path }),

  // Animation range to export (U1): Maya = first / last key (selection or scene),
  // playback range without keys; Houdini = playbar range.
  getAnimRange: (dcc: 'Maya' | 'Houdini', scope: 'scene' | 'selection', port?: number) =>
    apiCall<{ ok: boolean; start: number; end: number; source: 'keys' | 'timeline'; curves: number }>(
      'GET', dcc === 'Maya'
        ? `/dcc/maya/anim-range?scope=${scope}${port ? `&port=${port}` : ''}`
        : '/dcc/houdini/anim-range'),

  // Running instances of a DCC with their open scene (publish picker), and the
  // instance FLUX works with (backend clients without a port follow it: Houdini).
  getDccInstances: (dcc: string) =>
    apiCall<{ dcc: string; active: number | null; instances: { id: string; port: number; pid: number | null; label: string; scene: string | null; selection?: string[] }[] }>(
      'GET', `/dcc/instances/${encodeURIComponent(dcc)}`),
  // pid: the process seen on that port (A1): the backend refuses a port taken back by
  // another process instead of publishing from the wrong scene.
  setActiveInstance: (dcc: string, port: number | null, pid?: number | null) =>
    apiCall<{ ok: boolean }>('POST', '/dcc/active-instance', { dcc, port, pid: pid ?? null }),

  // Instances of one character in the Maya scene (U2): DINGO_01, DINGO_02...
  getMayaCharacterInstances: (name: string, port?: number) =>
    apiCall<{ ok: boolean; items: { node: string; label: string; instance: number; meshes: number }[] }>(
      'GET', `/dcc/maya/character-instances?name=${encodeURIComponent(name)}${port ? `&port=${port}` : ''}`),

  // Detect a stuck ("zombie") Maya still holding the commandPort (port 7001).
  getMayaPortStatus: () =>
    apiCall<{ stuck: boolean; pid: number | null; name: string | null }>('GET', '/dcc/maya/port_status'),

  // Terminate a stuck Maya holding the commandPort (re-verified server-side before killing).
  // Close one running instance of a DCC (sidebar instance menu). force = kill (unsaved work lost).
  closeDccInstance: (dcc: string, port: number, force = false) =>
    apiCall<{ closed: boolean; pid: number | null; needs_force: boolean; message: string }>(
      'POST', `/dcc/instances/${encodeURIComponent(dcc)}/close`, { port, force }),

  reapMayaPort: () =>
    apiCall<{ killed: boolean; pid: number | null; message: string }>('POST', '/dcc/maya/reap'),

  getDccAutostart: (dcc: string) =>
    apiCall<{ installed: boolean; startup_file: string | null }>('GET', `/dcc/${dcc}/autostart`),

  installDccAutostart: (dcc: string) =>
    apiCall<{ success: boolean; message: string; path: string | null }>('POST', `/dcc/${dcc}/autostart`),

  removeDccAutostart: (dcc: string) =>
    apiCall<{ success: boolean; message: string }>('DELETE', `/dcc/${dcc}/autostart`),

  // Console logs
  getLogs: (after = 0, level?: string) =>
    apiCall<{ records: LogRecord[] }>(
      'GET',
      `/logs?after=${after}${level ? `&level=${encodeURIComponent(level)}` : ''}`,
    ),

  clearLogs: () =>
    apiCall<{ ok: boolean }>('DELETE', '/logs'),

  // Publisher
  getPublishDestination: (project: string, base: string, ext: string, sequence = false, layered = false, rendered = false) =>
    apiCall<PublishDestination>('GET', `/publish/destination?${new URLSearchParams({
      project, base, ext, sequence: String(sequence), layered: String(layered), rendered: String(rendered) })}`),
  publish: (payload: PublishPayload) =>
    apiCall<PublishResult>('POST', '/publish', payload),

  // Action engine (declarative): the generic form renders these fields, and the
  // preview resolves the destination without copying anything.
  getPublishForm: () =>
    apiCall<ActionFormResponse>('GET', '/actions/publish/form'),

  previewPublish: (payload: {
    source_path: string
    project_name: string
    user?: string
    target_name?: string
  }) => apiCall<ActionPreviewResponse>('POST', '/actions/publish/preview', payload),

  getHoudiniState: () =>
    apiCall<HoudiniState>('GET', '/dcc/houdini/state'),

  publishHoudiniRop: (payload: HoudiniPublishPayload) =>
    apiCall<HoudiniPublishResult>('POST', '/dcc/houdini/publish', payload),

  // Maya
  getMayaConnectCmd: () =>
    apiCall<{ cmd: string; backend: string }>('GET', '/dcc/maya/connect_cmd'),

  // port targets a specific Maya instance (multi-instance); omit → base commandPort.
  importFileInMaya: (project_name: string, rel_path: string, port?: number, mode: 'import' | 'proxy' | 'reference' = 'import') =>
    apiCall<{ ok: boolean; file: string }>('POST', '/dcc/maya/import', { project_name, rel_path, port, mode }),
  // V4: what "Ouvrir dans..." loads for a file (asset / decor / shot first, layer second).
  getLoadTargets: (project: string, rel_path: string) =>
    apiCall<LoadTargets>('GET', `/dcc/load-targets?${new URLSearchParams({ project, rel_path })}`),

  publishMaya: (payload: {
    project_name: string
    filename:     string
    extension:    string
    scope?:       string
    is_sequence?: boolean
    frame_range?: [number, number] | [number, number, number]
    export_options?: Record<string, unknown>
    description?: string
    user?:        string
    port?:        number
  }) =>
    apiCall<{ ok: boolean; version_str: string; dest: string; warnings?: string[] }>('POST', '/dcc/maya/publish', payload),

  exportMayaLightUsd: (payload: {
    project_name: string
    asset:        string
    filename?:    string
    root?:        string   // one character instance node (U2), overrides scope
    mesh?:        string
    root_joint?:  string
    frame_start?: number
    frame_end?:   number
    fmt?:         string
    scope?:       string
    include_geo?:     boolean
    include_skel?:    boolean
    include_anim?:    boolean
    include_weights?: boolean
    include_uv?:      boolean
    // Publisher preset options (ADR 0034): { preset: 'model' | 'rig' | 'anim', ... }.
    options?:         Record<string, unknown>
    description?:     string
    user?:            string
    port?:            number
  }) =>
    apiCall<{ ok: boolean; asset: string; version: string; root: string; warnings?: string[] }>(
      'POST', '/dcc/maya/export-usd', payload),

  // What a USD preset would export from Maya (listing before the publish).
  getMayaUsdPreview: (preset: 'model' | 'rig' | 'anim' | 'look' | 'camera' | 'light', scope: 'scene' | 'selection',
                      start?: number, end?: number, port?: number) => {
    const qs = new URLSearchParams({ preset, scope })
    if (start !== undefined) qs.set('start', String(start))
    if (end !== undefined) qs.set('end', String(end))
    if (port) qs.set('port', String(port))
    return apiCall<MayaUsdPreview>('GET', `/dcc/maya/usd-preview?${qs}`)
  },

  exportHoudiniLightUsd: (payload: {
    project_name: string
    asset:        string
    filename?:    string
    skel_node?:   string
    mesh_node?:   string
    frame_start?: number
    frame_end?:   number
    fmt?:         string
    include_geo?:     boolean
    include_skel?:    boolean
    include_anim?:    boolean
    include_weights?: boolean
    include_uv?:      boolean
    description?:     string
    user?:            string
  }) =>
    apiCall<{ ok: boolean; asset: string; version: string; root: string; warnings?: string[] }>(
      'POST', '/dcc/houdini/export-usd', payload),

  // Look department (ADR 0019 A1b): the DCC exports its materials, the backend
  // rewrites them into /<NAME>/mtl + bindings and publishes the look layer.
  exportMayaLookUsd: (payload: {
    project_name: string
    filename:     string
    fmt?:         string
    scope?:       string
    description?: string
    user?:        string
    port?:        number
  }) =>
    apiCall<LookExportResult>('POST', '/dcc/maya/export-usd-look', payload),

  exportHoudiniLookUsd: (payload: {
    project_name: string
    filename:     string
    lop_node?:    string
    fmt?:         string
    description?: string
    user?:        string
  }) =>
    apiCall<LookExportResult>('POST', '/dcc/houdini/export-usd-look', payload),
  createSequenceRenderScene: (project: string, seq: string) =>
    apiCall<{ ok: boolean; created: boolean; path: string; shots?: string[]; without_stage?: string[] }>(
      'POST', '/dcc/houdini/sequence-render-scene', { project, seq }),

  // ZBrush
  publishZBrush: (payload: ZBrushPublishPayload) =>
    apiCall<ZBrushPublishResult>('POST', '/dcc/zbrush/publish', payload),

  cancelZBrush: () =>
    apiCall<{ cancelled: boolean }>('POST', '/dcc/zbrush/cancel'),

  // Nuke — publish acts on the selected node: FLUX builds a Write with the chosen
  // options, renders it into the versioned layout, removes it (.nk = scriptSaveAs).
  publishNuke: (payload: {
    project_name:   string
    filename:       string
    extension:      string
    export_options?: Record<string, unknown>
    is_sequence?:   boolean
    frame_range?:   [number, number]
    node_name?:     string
    colorspace?:    string
    description?:   string
    user?:          string
  }) =>
    apiCall<{ ok: boolean; path: string; version: number; version_str: string; is_sequence: boolean; warnings?: string[] }>(
      'POST', '/dcc/nuke/publish', payload),

  // Photoshop — save the active document into the FLUX layout over COM.
  publishPhotoshop: (payload: {
    project_name:   string
    filename:       string
    extension:      string
    export_options?: Record<string, unknown>
    description?:   string
    user?:          string
  }) =>
    apiCall<{ ok: boolean; path: string; version: number; version_str: string }>(
      'POST', '/dcc/photoshop/publish', payload),

  // Substance Painter — export maps via the in-app bridge, ingest under FLUX tokens,
  // optionally conform to .tx. Token-driven (type/name/step + variant).
  publishSubstance: (payload: {
    project_name: string
    type:         string                 // asset tokens (ADR 0097); the map is the task slot
    name:         string
    step:         string
    variant?:     string
    preset?:      string
    file_format?: string
    bit_depth?:   string
    conform_tx?:  boolean
    tx_only?:     boolean
    description?: string
    user?:        string
    texture_sets?: string[]
    size?:        number
    padding?:     string
    dilation?:    number
    maps?:        string[]                                              // output maps of the preset (fileName)
    map_params?:  Record<string, { format?: string; bit_depth?: string; size?: number }>  // per map overrides
    channels?:    PainterChannel[]                                      // "Canaux du shader" mode
  }) =>
    apiCall<{ ok: boolean; published?: string[]; tx?: string[] | null; warnings?: string[] }>('POST', '/dcc/substance/publish', payload),

  // What can be exported from the open Painter project / Mari geo (Publisher options).
  getSubstanceInfo: () =>
    apiCall<{ ok: boolean; project: string; texture_sets: { name: string; udim?: boolean; resolution?: number }[];
              presets?: PainterPreset[]; channels?: PainterChannel[] }>(
      'GET', '/dcc/substance/info', undefined, 25000),
  getTextureFormats: () =>
    apiCall<{ formats: Record<string, string[]>; sizes: number[] }>('GET', '/dcc/texture/formats'),
  // Unreal (ADR 0052): point the FLUX stage actor at a USD stage, reload changed layers.
  unrealOpenStage: (path: string, purpose: 'proxy' | 'render' = 'proxy') =>
    apiCall<{ ok: boolean; path: string; purpose: string; seconds: number }>(
      'POST', '/dcc/unreal/open-stage', { path, purpose }, 600000),
  unrealReload: () =>
    apiCall<{ ok: boolean; mode: 'targeted' | 'full'; changed?: string[]; seconds: number }>(
      'POST', '/dcc/unreal/reload', undefined, 600000),

  getMariInfo: () =>
    apiCall<{ ok: boolean; geo: string; mode?: 'channels' | 'nodes'
              channels: { name: string; size?: number; depth?: number; layers?: number
                          node?: string; input?: string; baked?: boolean }[] }>(
      'GET', '/dcc/mari/info', undefined, 25000),

  // Mari — export channels via the in-app bridge, ingest under FLUX tokens,
  // optionally conform to .tx.
  publishMari: (payload: {
    project_name: string
    type:         string                 // asset tokens (ADR 0097); the map is the task slot
    name:         string
    step:         string
    variant?:     string
    file_format?: string
    conform_tx?:  boolean
    tx_only?:     boolean
    description?: string
    user?:        string
    channels?:    string[]
    channel_params?: Record<string, { format?: string; bit_depth?: string; size?: number }>
  }) =>
    apiCall<{ ok: boolean; published?: string[]; tx?: string[] | null; warnings?: string[]; timings?: string }>('POST', '/dcc/mari/publish', payload, 3600000),

  // Level 1 file ingest (Substance Designer / Marvelous Designer): the artist
  // exports a file from the app; FLUX ingests it under FLUX naming. One method per
  // soft for a clear per-DCC entry point.
  publishDesigner: (payload: {
    project_name: string; source_path: string; target_name: string
    description?: string; user?: string
  }) => apiCall<{ ok: boolean; path: string }>('POST', '/dcc/designer/publish', payload),

  publishMarvelous: (payload: {
    project_name: string; source_path: string; target_name: string
    description?: string; user?: string
  }) => apiCall<{ ok: boolean; path: string }>('POST', '/dcc/marvelous/publish', payload),

  // Substance Designer bridge (Level 2, like Painter): graph maps / .sbsar / .sbs
  // exported by the in-app plugin, ingested under FLUX tokens.
  getDesignerInfo: () =>
    apiCall<{ ok: boolean; packages: DesignerPackage[]; current?: string }>(
      'GET', '/dcc/designer/info', undefined, 25000),
  publishDesignerBridge: (payload: {
    project_name: string
    type:         string                 // asset tokens (ADR 0097); the map is the task slot
    name:         string
    step:         string
    variant?:     string
    graphs?:      { package: string; graph: string; outputs?: string[] | null }[]
    file_format?: string
    size?:        number
    bit_depth?:   string
    maps?:        boolean
    sbsar?:       boolean
    sbs?:         boolean
    conform_tx?:  boolean
    tx_only?:     boolean
    description?: string
    user?:        string
  }) =>
    apiCall<{ ok: boolean; published?: string[]; tx?: string[] | null; warnings?: string[] }>(
      'POST', '/dcc/designer/bridge/publish', payload),

  // Marvelous Designer bridge: the open project exported (abc / obj / fbx / usd / glb,
  // + .zprj) by the bridge script, published under the composed FLUX name.
  getMarvelousInfo: () =>
    apiCall<{ ok: boolean; project: string; path?: string; formats: string[];
              patterns?: number | null; avatars?: number | null }>(
      'GET', '/dcc/marvelous/info', undefined, 25000),
  // Import a project file into the open Marvelous scene (Folder Manager "Ouvrir dans").
  importInMarvelous: (project_name: string, rel_path: string) =>
    apiCall<{ ok: boolean; function?: string; path?: string }>(
      'POST', '/dcc/marvelous/import', { project_name, rel_path }, 600000),
  publishMarvelousBridge: (payload: {
    project_name: string
    target_name:  string
    file_format?: string
    options?:     Record<string, unknown>
    with_zprj?:   boolean
    description?: string
    user?:        string
  }) =>
    apiCall<{ ok: boolean; published?: string[]; warnings?: string[] }>(
      'POST', '/dcc/marvelous/bridge/publish', payload),

  // Activity
  // Conditional variants used by the shared feed poller (FeedsProvider): send
  // the stored ETag, get a 304 (keep state) when nothing changed.
  getActivityConditional: (limit: number, etag?: string) =>
    apiGetConditional<{ events: ActivityEvent[]; unread_count: number }>(
      `/activity?limit=${limit}`, etag),

  // Personal notifications of ONE project for the current artist (retake 04):
  // scope 'self' = followed shots, favorite and assigned tasks; 'global' = every
  // event of the project, each annotated with its `reason`.
  getNotifications: (project: string, scope: 'self' | 'global', limit = 200) =>
    apiCall<{ events: ActivityEvent[]; followed_shots: FollowedShot[]; user: string }>(
      'GET', `/activity/notifications?${new URLSearchParams({ project, scope, limit: String(limit) })}`),

  // Publish copies running / waiting on this machine (shown while a publish is pending).
  getPublishQueue: () =>
    apiCall<{ active: number; waiting: number; max_parallel: number; max_mbps: number }>('GET', '/publish/queue'),

  getMentionsConditional: (etag?: string) =>
    apiGetConditional<{ mentions: ChatMention[]; unread_count: number }>(
      '/activity/chat/mentions', etag),

  // Older, rotated events from the cold archives (Activity page "load older").
  // On demand only — never polled.
  getActivityHistory: (limit = 200, offset = 0, kind: 'activity' | 'mentions' = 'activity') =>
    apiCall<{ events: ActivityEvent[]; has_more: boolean }>(
      'GET', `/activity/history?limit=${limit}&offset=${offset}&kind=${kind}`),

  markAllRead: () =>
    apiCall<{ success: boolean }>('POST', '/activity/read-all'),

  // Team chat is per project (DOSSIER_PROJETS/<project>/teamChat.json).
  getChat: (project: string, limit?: number) =>
    apiCall<{ messages: ChatMessage[]; users: string[] }>(
      'GET', `/activity/chat?project=${encodeURIComponent(project)}${limit ? `&limit=${limit}` : ''}`),

  sendChat: (project: string, message: string, user?: string) =>
    apiCall<{ success: boolean }>('POST', '/activity/chat', { project, message, user }),

  markMentionsRead: (user?: string) =>
    apiCall<{ success: boolean }>('POST', '/activity/chat/mentions/read', { user }),

  // Files
  // N8: deep settings (project.json + publish switches of this machine).
  getAdvancedSettings: (project?: string) =>
    apiCall<{ project: AdvancedProject | null; switches: Record<string, AdvancedSwitch> }>(
      'GET', `/settings/advanced${project ? `?project=${encodeURIComponent(project)}` : ''}`),
  putAdvancedProject: (project: string, values: Record<string, unknown>) =>
    apiCall<AdvancedProject>('PUT', '/settings/advanced/project', { project, values }),
  putAdvancedSwitches: (values: Record<string, boolean | number | null>) =>
    apiCall<Record<string, AdvancedSwitch>>('PUT', '/settings/advanced/switches', { values }),

  // N7: note of a published file (modif_logs.json): the version clicked + the history.
  getPublishNote: (project_name: string, relPath: string) =>
    apiCall<{ base: string; version: string | null; latest: PublishNoteEntry | null; history: PublishNoteEntry[] }>(
      'GET', `/files/projects/${encodeURIComponent(project_name)}/publish-note?rel_path=${encodeURIComponent(relPath)}`),

  // Raw modif_logs.json entries touching a file, plus the folder's full log
  // (fallback when the file is not a publish output but the folder has a log).
  getFileLog: (project_name: string, relPath: string) =>
    apiCall<{
      base: string; version: string | null;
      matched: Record<string, unknown>[];
      folder_log: Record<string, unknown>[];
      folder_path: string;
    }>('GET', `/files/projects/${encodeURIComponent(project_name)}/file-log?rel_path=${encodeURIComponent(relPath)}`),

  // Disk manager: heaviest files under DOSSIER_PROJETS, optionally scoped to a project.
  getDiskUsage: (project?: string, limit = 200) =>
    apiCall<{
      root: string; total_bytes: number; file_count: number;
      top_files: { rel: string; project: string; size: number; mtime: number }[];
      by_project: { project: string; size: number; file_count: number }[];
    }>('GET', `/system/disk-usage?limit=${limit}${project ? `&project=${encodeURIComponent(project)}` : ''}`),

  // Settings > Desinstaller FLUX: what the uninstaller would remove / keep (read only).
  getUninstallPlan: () =>
    apiCall<{ remove: { label: string; paths: string[] }[]; keep: string[] }>('GET', '/system/uninstall-plan'),

  // setup: also list the project's setup files (_flux_setup/ and its JSON), hidden by default.
  browseProject: (project_name: string, subpath?: string, setup = false) => {
    const q = new URLSearchParams()
    if (subpath) q.set('subpath', subpath)
    if (setup) q.set('setup', 'true')
    const qs = q.toString()
    return apiCall<{ path: string; folders: { name: string; path: string }[]; files: FileEntry[] }>('GET', `/files/projects/${project_name}/browse${qs ? `?${qs}` : ''}`)
  },

  // Folder Manager
  // Copy Path Relative: $FLUX/DOSSIER_PROJETS/$PROD/.../$SEQ/$SHOT (FLUX Work scene variables).
  getRelativePath: (project: string, rel_path: string) =>
    apiCall<{ path: string }>('GET', `/folder/projects/${encodeURIComponent(project)}/relative-path?rel_path=${encodeURIComponent(rel_path)}`),
  getTokens: (project: string) =>
    apiCall<{ tokens: FluxTokens }>('GET', `/folder/projects/${encodeURIComponent(project)}/tokens`),

  getProjects: () =>
    apiCall<{ projects: string[] }>('GET', '/folder/projects'),

  // Active project — single source of truth, persisted backend-side (config.json)
  getCurrentProject: () =>
    apiCall<{ project: string | null }>('GET', '/project/current'),

  setCurrentProject: (project: string) =>
    apiCall<{ project: string }>('PUT', '/project/current', { project }),

  // Work profiles shared by a project (project.json "ui.work_profiles", ADR 0042)
  getProjectWorkProfiles: (project: string) =>
    apiCall<{ profiles: unknown[] }>('GET', `/folder/projects/${encodeURIComponent(project)}/work-profiles`),
  setProjectWorkProfiles: (project: string, profiles: unknown[]) =>
    apiCall<{ profiles: unknown[] }>('PUT', `/folder/projects/${encodeURIComponent(project)}/work-profiles`, { profiles }),

  // project.json and its schema (the advanced settings window is generated from it).
  getProjectConfig: (project: string) =>
    apiCall<{ config: Record<string, unknown>; warnings: string[]; schema: Record<string, unknown>; installed_versions: Record<string, string[]> }>(
      'GET', `/folder/projects/${encodeURIComponent(project)}/config`),
  putProjectConfig: (project: string, settings: Record<string, unknown>) =>
    apiCall<{ config: Record<string, unknown> }>('PUT', `/folder/projects/${encodeURIComponent(project)}/config`, { settings }),

  createProject: (name: string, painter_presets?: string[]) =>
    apiCall<{ name: string; path: string }>('POST', '/folder/projects', { name, painter_presets: painter_presets ?? null }),
  // Painter export presets: shipped with FLUX (bundled) and those of a project.
  getPainterPresets: (project?: string) =>
    apiCall<{ bundled: string[]; project: string[] }>('GET', `/dcc/substance/presets${project ? `?project=${encodeURIComponent(project)}` : ''}`),
  putPainterPresets: (project: string, presets: string[]) =>
    apiCall<{ project: string[] }>('PUT', '/dcc/substance/presets', { project, presets }),

  // Hard-delete a whole project folder. Destructive: only call after the typed
  // confirmation in the Archives view.
  deleteProject: (name: string) =>
    apiCall<{ deleted: string }>('DELETE', `/folder/projects/${encodeURIComponent(name)}`),

  scanHoudiniBackups: (project: string) =>
    apiCall<HoudiniBackupScan>('GET', `/folder/projects/${encodeURIComponent(project)}/cleanup/houdini-backups`, undefined, 300000),
  applyHoudiniBackups: (project: string, ids: string[]) =>
    apiCall<{ deleted: number; freed: number; errors: string[]; journal: string }>(
      'POST', `/folder/projects/${encodeURIComponent(project)}/cleanup/houdini-backups`, { ids }, 300000),

  suggestTokens: (params: {
    project: string; field: 'name' | 'step' | 'task' | 'variant'; mode?: 'asset' | 'shot'
    type?: string; name?: string; step?: string; task?: string; seq?: string; shot?: string
  }) => {
    const qs = new URLSearchParams({ project: params.project, field: params.field, mode: params.mode ?? 'asset' })
    for (const k of ['type', 'name', 'step', 'task', 'seq', 'shot'] as const) {
      const v = params[k]
      if (v) qs.set(k, v)
    }
    return apiCall<{ suggestions: string[] }>('GET', `/folder/suggest?${qs}`)
  },

  createAsset: (project: string, type: string, name: string) =>
    apiCall<{ name: string; type: string; path: string }>('POST', '/folder/assets', { project, type, name }),

  getSequences: (project: string) =>
    apiCall<{ sequences: string[]; episodes: Record<string, string | null>
              padding: { ep: number; seq: number; shot: number } }>('GET', `/folder/projects/${project}/sequences`),

  createSequence: (project: string, seq_number: number, ep?: string | number | null) =>
    apiCall<{ seq: string; path: string }>('POST', '/folder/sequences', { project, seq_number, ep: ep ?? null }),

  // shots are "seq/shot" keys (["010/0020", ...])
  getShots: (project: string, seq: string) =>
    apiCall<{ shots: string[] }>('GET', `/folder/projects/${project}/sequences/${seq}/shots`),

  createShot: (project: string, seq_number: number, shot_number: number, ep?: string | number | null) =>
    apiCall<{ seq: string; shot: string; path: string }>('POST', '/folder/shots', { project, seq_number, shot_number, ep: ep ?? null }),

  // Step / task folder made by hand (ADR 0103). preview = only the path it would have.
  taskFolder: (req: TaskFolderEntity & {
    project: string; step: string; task: string; variant: string; software: WorkSoftware | ''; preview: boolean
  }) => apiCall<{ rel_path: string; step: string; exists: boolean }>('POST', '/folder/task-folder', req),

  deleteItem: (project: string, subpath: string[], name: string) =>
    apiCall<{ deleted: string }>('DELETE', '/folder/items', { project, subpath: subpath.join('/'), name }),

  copyItem: (project: string, subpath: string[], name: string, dstSubpath: string[], newName?: string) =>
    apiCall<{ name: string; path: string }>('POST', '/folder/copy', {
      project, subpath: subpath.join('/'), name,
      dst_subpath: dstSubpath.join('/'), new_name: newName ?? '',
    }),

  getLocks: (project: string) =>
    apiCall<{ locked: string[] }>('GET', `/folder/projects/${encodeURIComponent(project)}/locks`),

  setLock: (project: string, subpath: string[], name: string, locked: boolean) =>
    apiCall<{ locked: string[] }>('POST', '/folder/locks', {
      project, subpath: subpath.join('/'), name, locked,
    }),

  patchItem: (project: string, subpath: string[], name: string, newName?: string, newSubpath?: string[]) =>
    apiCall<{ name: string; path: string }>('PATCH', '/folder/items', {
      project, subpath: subpath.join('/'), name,
      new_name: newName ?? '', new_subpath: newSubpath !== undefined ? newSubpath.join('/') : '',
    }),

  // Presets (template library — RETAKES-3)
  // builtin: also the read-only presets shipped by FLUX (Template Editor, New Scene).
  listPresets: (project: string, builtin = false) =>
    apiCall<{ presets: Preset[] }>('GET', `/folder/projects/${encodeURIComponent(project)}/presets${builtin ? '?builtin=1' : ''}`),

  addPreset: (project: string, name?: string) =>
    apiCall<{ ok: boolean; preset: Preset; presets: Preset[] }>(
      'POST', `/folder/projects/${encodeURIComponent(project)}/presets`, { name: name ?? '' }),

  linkPreset: (project: string, presetId: string, srcPath: string) =>
    apiCall<{ ok: boolean; preset: Preset; presets: Preset[] }>(
      'PUT', `/folder/projects/${encodeURIComponent(project)}/presets/${encodeURIComponent(presetId)}/link`,
      { src_path: srcPath }),

  unlinkPreset: (project: string, presetId: string) =>
    apiCall<{ ok: boolean; preset: Preset; presets: Preset[] }>(
      'PUT', `/folder/projects/${encodeURIComponent(project)}/presets/${encodeURIComponent(presetId)}/unlink`),

  renamePreset: (project: string, presetId: string, name: string) =>
    apiCall<{ ok: boolean; preset: Preset; presets: Preset[] }>(
      'PUT', `/folder/projects/${encodeURIComponent(project)}/presets/${encodeURIComponent(presetId)}/rename`,
      { name }),

  deletePreset: (project: string, presetId: string) =>
    apiCall<{ ok: boolean; presets: Preset[] }>(
      'DELETE', `/folder/projects/${encodeURIComponent(project)}/presets/${encodeURIComponent(presetId)}`),

  dropPreset: (project: string, presetId: string, destSubpath: string) =>
    apiCall<{ ok: boolean; name: string; path: string }>(
      'POST', `/folder/projects/${encodeURIComponent(project)}/presets/${encodeURIComponent(presetId)}/drop`,
      { dest_subpath: destSubpath }),

  setPresetMeta: (project: string, presetId: string, task: string, soft: string) =>
    apiCall<{ ok: boolean; preset: Preset; presets: Preset[] }>(
      'PUT', `/folder/projects/${encodeURIComponent(project)}/presets/${encodeURIComponent(presetId)}/meta`,
      { task, soft }),

  launchPreset: (project: string, presetId: string, dcc: string, version?: string) =>
    apiCall<LaunchResult & { ok: boolean; scene: string }>(
      'POST', `/folder/projects/${encodeURIComponent(project)}/presets/${encodeURIComponent(presetId)}/launch`,
      { dcc, version }),

  // FLUX Work (ADR 0103): saved Maya and Houdini scenes wNNN of a task, newest first.
  getWorkVersions: (work: WorkTask) => apiCall<{ versions: WorkVersion[] }>('POST', '/work/versions', work),

  // The software saves its open scene as the next version. saved false = ask the artist, then call with confirmed.
  saveWork: (req: WorkTask & { software: WorkSoftware; port: number | null; comment: string; confirmed: boolean }) =>
    apiCall<{ saved: true; version: string; scene: string } | { saved: false; questions: WorkQuestion[] }>(
      'POST', '/work/save', req, 600000),

  // Merge a .hip into the open Houdini scene (never opened: no save can be overwritten).
  importSceneInHoudini: (project: string, rel_path: string, accept_license: boolean) =>
    apiCall<{ ok: boolean; result: { merged: boolean; needs_license_confirmation?: boolean; license: string;
                                     license_changed?: boolean; warning?: string; nodes?: string[] } }>(
      'POST', '/dcc/houdini/import/scene', { project, rel_path, accept_license }),

  // DCC
  // ADR 0097 template read back from a path: entity keys + version, "" when absent.
  getFluxTokensFromPath: (project: string, rel_path: string) =>
    apiCall<FluxEntityTokens>(
      'GET', `/dcc/houdini/importer/path_to_tokens?project=${encodeURIComponent(project)}&rel_path=${encodeURIComponent(rel_path)}`,
    ),

  // Body = the entity keys + version (getFluxTokensFromPath output passed as is), or rel_path.
  createFluxImporterNode: (params: Partial<FluxEntityTokens> & { project?: string; rel_path?: string }) =>
    apiCall<{ ok: boolean; result?: { node_path?: string; resolved_path?: string; mode?: string } }>(
      'POST', '/dcc/houdini/importer/create_node', params,
    ),

  // LOP: add the file to the selected Reference / Sublayer LOP, else a new one.
  houdiniImportLop: (project: string, rel_path: string, mode: 'reference' | 'payload' | 'sublayer') =>
    apiCall<{ ok: boolean; result?: { node_path?: string; mode?: string; entry?: number } }>(
      'POST', '/dcc/houdini/import/lop', { project, rel_path, mode },
    ),

  // Shelf
  getShelves: () =>
    apiCall<Record<string, { versions: string[]; installed: Record<string, boolean>; hdas_installed: Record<string, boolean> }>>('GET', '/shelf'),

  installShelf: (dcc: string, version: string) =>
    apiCall<{ success: boolean; message: string }>('POST', '/shelf/install', { dcc, version }),

  // Old FLUX files of a DCC after a reinstall (only FLUX's own, with why), then remove the ticked ones.
  getStaleShelfFiles: (dcc: string, version: string) =>
    apiCall<{ items: { path: string; reason: string }[] }>('GET', `/shelf/stale?dcc=${encodeURIComponent(dcc)}&version=${encodeURIComponent(version)}`),

  removeStaleShelfFiles: (dcc: string, version: string, paths: string[]) =>
    apiCall<{ removed: string[]; skipped: string[]; failed: string[] }>('POST', '/shelf/stale/remove', { dcc, version, paths }),

  removeShelf: (dcc: string, version: string) =>
    apiCall<{ success: boolean; message: string }>('DELETE', '/shelf', { dcc, version }),

  // Maya tools → single Flux shelf (checkable, selection persisted)
  getTools: () =>
    apiCall<{ versions: string[]; tools: { id: string; label: string; selected: boolean }[]; installed: Record<string, boolean> }>('GET', '/shelf/tools'),

  applyTools: (version: string, tool_ids: string[]) =>
    apiCall<{ success: boolean; message: string }>('POST', '/shelf/tools/apply', { version, tool_ids }),

  // USD Assembler
  assembleRecipe: (recipe: unknown, project?: string, strict = true) =>
    apiCall<{
      success: boolean
      root?: string
      layers?: string[]
      issues: { level: string; msg: string; prim: string | null }[]
    }>('POST', '/usd/assemble', { recipe, project, strict }),

  // Published layered-USD versions for a component slot (feeds the slot editor's
  // version dropdown). Empty `versions` when nothing is published for asset+step.
  getUsdLayers: (project: string, asset: string, step: string, task = '', variant = '') => {
    const qs = new URLSearchParams({ project, asset, step })
    if (task) qs.set('task', task)
    if (variant) qs.set('variant', variant)
    return apiCall<{
      project: string
      asset: string
      step: string
      versions: Record<string, { base: string; layers: string[] }>
    }>('GET', `/usd/layers?${qs}`)
  },

  // Contextual suggestions for the assembler comboboxes, scanned from disk.
  getUsdSteps: (project: string, asset: string) =>
    apiCall<{ project: string; asset: string; steps: string[] }>('GET', `/usd/steps?${new URLSearchParams({ project, asset })}`),

  getUsdTasks: (project: string, asset: string, step = '') => {
    const qs = new URLSearchParams({ project, asset })
    if (step) qs.set('step', step)
    return apiCall<{ project: string; asset: string; step: string; tasks: string[] }>('GET', `/usd/tasks?${qs}`)
  },

  getUsdVariants: (project: string, asset: string, step: string, task = '') => {
    const qs = new URLSearchParams({ project, asset, step })
    if (task) qs.set('task', task)
    return apiCall<{ project: string; asset: string; step: string; task: string; variants: string[] }>('GET', `/usd/variants?${qs}`)
  },

  // Existing components (ADR 0018) and assemblies of the project (assembler default view).
  getUsdLibrary: (project: string) => {
    const qs = new URLSearchParams({ project })
    return apiCall<UsdLibrary>('GET', `/usd/library?${qs}`)
  },

  // Crowd (A6, ADR 0022): which assets share a rig and which clips fit them.
  getUsdCrowdCompat: (project: string) => {
    const qs = new URLSearchParams({ project })
    return apiCall<UsdCrowdCompat>('GET', `/usd/crowd/compat?${qs}`)
  },


  // ADR 0023: components are created by hand, then edited through their recipe.
  refreshUsdComponent: (project: string, name: string) =>
    apiCall<UsdComponentResult>('POST', '/usd/component/refresh', { project, name }),
  // ADR 0024: created with empty blocks (model / look / rig unless *blocks* is given).
  createUsdComponent: (project: string, name: string, blocks?: string[], steps?: string[]) =>
    apiCall<UsdComponentResult>('POST', '/usd/component/create', { project, name, blocks, steps: steps ?? [] }),
  saveUsdComponent: (project: string, name: string, recipe: UsdComponentRecipe) =>
    apiCall<UsdComponentResult>('POST', '/usd/component/save', { project, name, recipe }),
  addProposedUsdComponent: (project: string, name: string) =>
    apiCall<UsdComponentResult>('POST', '/usd/component/add-proposed', { project, name }),

  // A3: new versioned assembly (empty or copy of *source*) and edits (each = new version).
  createUsdAssembly: (project: string, name: string, source?: string) =>
    apiCall<UsdAssemblyEditResult>('POST', '/usd/assembly/create', { project, name, source }),
  editUsdAssembly: (project: string, name: string, ops: UsdAssemblyOp[]) =>
    apiCall<UsdAssemblyEditResult>('POST', '/usd/assembly/edit', { project, name, ops }),
  // Assembled USD of one asset (component or decor assembly), Production "USD" task.
  getUsdAsset: (project: string, name: string) =>
    apiCall<UsdAssetInfo>('GET', `/usd/asset?${new URLSearchParams({ project, name })}`),

  // Shot stage (ADR 0020) of one shot: state, version, layers.
  getUsdShot: (project: string, seq: string, shot: string) =>
    apiCall<{ project: string; shots: UsdShotInfo[] }>('GET', `/usd/shots?${new URLSearchParams({ project, seq, shot })}`),

  generateUsdShot: (project: string, seq: string, shot: string, user: string, frozen = false) =>
    apiCall<{ ok: boolean; changed: boolean; version: string; last: string; warnings: string[] }>(
      'POST', '/usd/shot/generate', { project, seq, shot, user, frozen }),

  // step -> department + what FLUX exports (asset steps, shot steps).
  getUsdDepartments: () =>
    apiCall<{ steps: Record<string, UsdTaskContribution>; order: Record<string, number>
              shot_steps?: Record<string, UsdTaskContribution> }>(
      'GET', '/usd/departments'),

  // Read-only composition of a published USD file (prims, variants, layers used).
  getUsdComposition: (project: string, file: string) => {
    const qs = new URLSearchParams({ project, file })
    return apiCall<UsdComposition>('GET', `/usd/composition?${qs}`)
  },

  // Read instance placements from the open DCC: layout vNNN + last, then a new assembly version.
  publishUsdLayout: (project: string, name: string, dcc: 'houdini' | 'maya') =>
    apiCall<UsdAssemblyEditResult & { layout_version: string; layout: string; placements: number }>(
      'POST', '/usd/assembly/layout/publish', { project, name, dcc }),

  // ── Production Tab ─────────────────────────────────────────────────────────
  // GET returns production + reconciled publishes; PUT replaces the store.
  getProduction: (project: string) =>
    apiCall<ProductionPayload>('GET', `/production/${encodeURIComponent(project)}`),
  // Conditional variant used by useProduction: 304 when the server store is unchanged.
  getProductionConditional: async (project: string, etag?: string) => {
    const result = await apiGetConditional<ProductionPayload & { production_version?: string }>(
      `/production/${encodeURIComponent(project)}`, etag)
    if (result.data) trackProduction(result.data.production, result.data.production_version)
    return result
  },

  // Saving production.json also mirrors the planning to disk (create-only) on the
  // backend — there is no separate "materialize" call any more; structure is kept
  // in sync automatically in both directions.
  // Refused with 409 when the store moved since this document was loaded.
  setProduction: (project: string, production: ProductionState) => saveProduction(project, production),

  // Fan out a "comment" activity event so favorited-task subscribers see it in
  // Activity. Persistence of the comment itself is already in production.json
  // (frontend's debounced PUT handles that side).
  notifyProductionComment: (project: string, payload: {
    type:  string
    name:  string
    step:  string
    task?: string | null
    text?: string
    retake?: boolean
  }) =>
    apiCall<{ success: boolean }>(
      'POST', `/production/${encodeURIComponent(project)}/comment`, payload),

  // Resolve a Production entity's on-disk folder + file count, to warn before
  // archiving (prevention message). exists=false → nothing on disk (ghost).
  getEntityFolder: (project: string, params: {
    kind: 'asset' | 'shot' | 'seq'
    type?: string; name?: string
    seq?: string; shot?: string
  }, opts: { count?: boolean } = {}) => {
    const qs = new URLSearchParams({ kind: params.kind })
    if (params.type)        qs.set('type', params.type)
    if (params.name)        qs.set('name', params.name)
    if (params.seq)         qs.set('seq', params.seq)
    if (params.shot)        qs.set('shot', params.shot)
    if (opts.count === false) qs.set('count', 'false')   // folder only, no recursive walk
    return apiCall<{ rel_path: string; exists: boolean; file_count: number }>(
      'GET', `/production/${encodeURIComponent(project)}/entity-folder?${qs}`)
  },

  // Open the project's production.json in the system editor (409: not a file backend).
  openProductionJson: (project: string) =>
    apiCall<{ ok: boolean }>('POST', `/production/${encodeURIComponent(project)}/open-json`),

  // Move an entity folder into <project>/ARCHIVE/<timestamp>/ (never hard-delete).
  // The caller removes the logical entity from production.json after this resolves.
  archiveEntity: (project: string, relPath: string) =>
    apiCall<{ archived: boolean; archived_to?: string; reason?: string }>(
      'POST', `/production/${encodeURIComponent(project)}/archive`, { rel_path: relPath }),

  // Delete a sequence / shot server-side: archive its folders (shot + comp / lighting),
  // drop its tokens, remove it from production.json with a tombstone (never comes back).
  // Rename a sequence / shot in production.json AND on disk (refused with 409 while it
  // holds published files: their names and USD paths carry the old name).
  renameSeqShot: (project: string, kind: 'seq' | 'shot', seq: string, shot: string, newName: string) =>
    apiCall<{ ok: boolean; archived: string; path: string; warnings: string[] }>(
      'POST', `/production/${encodeURIComponent(project)}/rename-seq-shot`, { kind, seq, shot, new: newName }),

  renameAsset: (project: string, type: string, name: string, newName: string) =>
    apiCall<{ ok: boolean; archived: string }>(
      'POST', `/production/${encodeURIComponent(project)}/rename-asset`, { type, name, new: newName }),

  // Team calendar of a project: commitments, proposals (ping) and answers.
  getCalendar: (project: string) =>
    apiCall<{ items: CalendarItem[]; me: string }>('GET', `/calendar/${encodeURIComponent(project)}`),
  // Tractor farm render (ADR 0015, backend routers/render.py)
  renderSettings: (project: string) =>
    apiCall<RenderSettingsResponse>('GET', `/render/settings?project=${encodeURIComponent(project)}`),
  renderSaveSettings: (project: string, patch: Partial<RenderSettings>) =>
    apiCall<RenderSettingsResponse>('PUT', `/render/settings?project=${encodeURIComponent(project)}`, patch),
  renderShots: (project: string) =>
    apiCall<{ shots: RenderShot[] }>('GET', `/render/shots?project=${encodeURIComponent(project)}`),
  renderUsdRange: (project: string, path: string) =>
    apiCall<{ frame_start: number | null; frame_end: number | null }>('GET',
      `/render/usd_range?project=${encodeURIComponent(project)}&path=${encodeURIComponent(path)}`),
  renderSubmit: (body: {
    project: string; seq?: string; shot?: string; usd_path?: string
    frame_start?: number; frame_end?: number; renderer?: string; freeze?: boolean; chunk_size?: number
    start_at?: string   // "YYYY-MM-DDTHH:MM" local; omitted = now
    freeze_when?: RenderFreezeWhen   // with start_at: freeze when the job starts or now; omitted = team default
    hosts?: string[]; groups?: string[]   // only these machines / groups (team groups or rooms)
    share_percent?: number; share_of?: RenderShareBase   // omitted = team default (job_share)
    priority?: number   // this job only, omitted = team default
    denoise?: boolean; denoise_crossframe?: boolean   // RenderMan denoise_batch after the render (same job)
  }) => apiCall<RenderSubmitResult>('POST', '/render/submit', body, 120000),   // freezing can be slow
  // Denoise of an already rendered sequence (RenderMan denoise_batch on the farm, into <folder>/denoised).
  renderDenoise: (body: {
    project: string; path: string; frame_start?: number; frame_end?: number; crossframe?: boolean; priority?: number
  }) => apiCall<{
    dry_run: boolean; jid?: number | null; files: { alf: string; json: string }; title: string; output: string
    frames: [number, number]; count: number; pattern: string; warnings: string[]; priority_warning?: string | null
  }>('POST', '/render/denoise', body, 60000),
  renderJobs: (project: string, scope: RenderJobScope, days = 30) =>
    apiCall<{ jobs: RenderJob[]; dry_run?: boolean; tractor_project?: string; finished?: { jid: number; title: string; output?: string }[] }>(
      'GET', `/render/jobs?project=${encodeURIComponent(project)}&scope=${scope}&days=${days}`),
  renderJobTasks: (project: string, jid: number) =>
    apiCall<{ tasks: RenderTask[] }>('GET', `/render/jobs/${jid}/tasks?project=${encodeURIComponent(project)}`),
  renderTaskLog: (project: string, jid: number, tid: number) =>
    apiCall<{ log: string }>('GET', `/render/jobs/${jid}/tasks/${tid}/log?project=${encodeURIComponent(project)}`, undefined, 60000),
  renderLast: (project: string) =>
    apiCall<{ last: Partial<RenderLastForm> }>('GET', `/render/last?project=${encodeURIComponent(project)}`),
  renderSaveLast: (project: string, last: RenderLastForm) =>
    apiCall<{ ok: boolean }>('PUT', `/render/last?project=${encodeURIComponent(project)}`, last),
  // Exit codes seen on the team's failed FLUX renders (husk), most frequent first; proposed = can be added.
  renderExitCodes: (project: string) =>
    apiCall<{ codes: RenderExitCode[]; warning: string | null }>('GET',
      `/render/exit_codes?project=${encodeURIComponent(project)}`),
  renderTractorProjects: (project: string) =>
    apiCall<{ projects: { name: string; jobs: number }[]; current: string }>('GET',
      `/render/tractor_projects?project=${encodeURIComponent(project)}`),
  renderFarm: (project: string) =>
    apiCall<RenderFarm>('GET', `/render/farm?project=${encodeURIComponent(project)}`),
  renderJobAction: (project: string, jid: number, action: RenderJobAction) =>
    apiCall<unknown>('POST', `/render/jobs/${jid}/${action}?project=${encodeURIComponent(project)}`),
  renderJobPriority: (project: string, jid: number, priority: number) =>
    apiCall<{ jid: number; priority: number; priority_warning: string | null }>('POST',
      `/render/jobs/${jid}/priority?project=${encodeURIComponent(project)}`, { priority }),
  // Environment screen (school farm config, locked by "Understand" + password; backend checks both)
  renderEnvState: (project: string, unlock: RenderEnvUnlock) =>
    apiCall<RenderEnvState>('POST', `/render/env/state?project=${encodeURIComponent(project)}`, unlock),
  renderEnvShares: (project: string, unlock: RenderEnvUnlock, teams: Record<string, RenderShareRule>) =>
    apiCall<{ path: string; backup: string; shares: Record<string, Record<string, RenderShareRule>> }>('PUT',
      `/render/env/shares?project=${encodeURIComponent(project)}`, { ...unlock, teams }),
  renderEnvReload: (project: string, unlock: RenderEnvUnlock) =>
    apiCall<{ reloaded: string }>('POST', `/render/env/reload?project=${encodeURIComponent(project)}`, unlock),
  // Engine dispatch trace of a job ("Trace Job"), read only, any job.
  renderJobTrace: (project: string, jid: number) =>
    apiCall<{ trace: string }>('GET', `/render/jobs/${jid}/trace?project=${encodeURIComponent(project)}`, undefined, 60000),

  getCalendarPublishes: (project: string, start: string, end: string) =>
    apiCall<{ publishes: CalendarPublish[] }>('GET', `/calendar/${encodeURIComponent(project)}/publishes?start=${start}&end=${end}`),
  createCalendarItem: (project: string, body: { title: string; owner: string; start: string; end: string; note: string; link: string }) =>
    apiCall<{ item: CalendarItem }>('POST', `/calendar/${encodeURIComponent(project)}/items`, body),
  respondCalendarItem: (project: string, id: string, action: 'accept' | 'postpone' | 'decline', start = '', end = '') =>
    apiCall<{ item: CalendarItem }>('POST', `/calendar/${encodeURIComponent(project)}/items/${encodeURIComponent(id)}/respond`, { action, start, end }),
  updateCalendarItem: (project: string, id: string, patch: Partial<Pick<CalendarItem, 'title' | 'note' | 'link' | 'start' | 'end' | 'status'>>) =>
    apiCall<{ item: CalendarItem }>('PATCH', `/calendar/${encodeURIComponent(project)}/items/${encodeURIComponent(id)}`, patch),
  deleteCalendarItem: (project: string, id: string) =>
    apiCall<{ ok: boolean }>('DELETE', `/calendar/${encodeURIComponent(project)}/items/${encodeURIComponent(id)}`),

  // Lock / unlock a sequence or shot (unlock needs phrase "Understand").
  lockSeqShot: (project: string, kind: 'seq' | 'shot', seq: string, shot: string, locked: boolean, phrase = '') =>
    apiCall<{ ok: boolean; locked: { by: string; at: string } | null }>(
      'POST', `/production/${encodeURIComponent(project)}/lock`, { kind, seq, shot, locked, phrase }),

  deleteSeqShot: (project: string, kind: 'seq' | 'shot', seq: string, shot = '') =>
    apiCall<{ ok: boolean; archived: string[]; tokens_dropped: string[]; removed_ids: string[] }>(
      'POST', `/production/${encodeURIComponent(project)}/delete-seq-shot`, { kind, seq, shot }),

  // Composer ghost-token: resolve a token's folder + file count (to warn before
  // archiving it from the Publisher).
  getTokenFolder: (project: string, params: {
    field: 'name' | 'task' | 'seq' | 'shot'
    type?: string; name?: string; step?: string
    task?: string; seq?: string; shot?: string
  }) => {
    const qs = new URLSearchParams({ field: params.field })
    for (const k of ['type', 'name', 'step', 'task', 'seq', 'shot'] as const) {
      if (params[k]) qs.set(k, params[k] as string)
    }
    return apiCall<{ rel_path: string; exists: boolean; file_count: number }>(
      'GET', `/production/${encodeURIComponent(project)}/token-folder?${qs}`)
  },

  // Archive a composer token's folder (into ARCHIVE/) and drop it from tokens.json.
  archiveToken: (project: string, params: {
    field: 'name' | 'task' | 'seq' | 'shot'
    type?: string; name?: string; step?: string
    task?: string; seq?: string; shot?: string
  }) =>
    apiCall<{ archived: boolean; archived_to?: string }>(
      'POST', `/production/${encodeURIComponent(project)}/archive-token`, params),

  // ── Reference media (/ref embed zone) ──────────────────────────────────────
  // Resolve the project-relative root of a step / task (where /ref lives).
  // Authoritative on the backend (ADR 0097 layout).
  resolveRefPath: (project: string, params: {
    kind: 'asset' | 'shot' | 'seq'
    type?: string; name?: string
    seq?: string; shot?: string
    step?: string; task?: string
  }) => {
    const qs = new URLSearchParams({ kind: params.kind })
    for (const k of ['type', 'name', 'seq', 'shot', 'step', 'task'] as const) {
      const v = params[k]
      if (v) qs.set(k, v)
    }
    return apiCall<{ rel_path: string }>(
      'GET', `/production/${encodeURIComponent(project)}/ref/resolve?${qs}`)
  },

  // Deposit a dropped image/video as the next version; the raw File is the body.
  depositRef: async (project: string, relPath: string, file: File) => {
    const qs = new URLSearchParams({ rel_path: relPath, filename: file.name })
    const res = await fetch(
      `${BASE_URL}/production/${encodeURIComponent(project)}/ref?${qs}`,
      { method: 'POST', headers: { 'Content-Type': file.type || 'application/octet-stream' }, body: file },
    )
    if (!res.ok) {
      let detail = `HTTP ${res.status}`
      try { detail = (await res.json()).detail ?? detail } catch {}
      throw new Error(detail)
    }
    return res.json() as Promise<{ ok: boolean; version: string; file: string; ext: string; kind: string }>
  },

  getRefLatest: (project: string, relPath: string) => {
    const qs = new URLSearchParams({ rel_path: relPath })
    return apiCall<{ found: boolean; file?: string; ext?: string; kind?: string }>(
      'GET', `/production/${encodeURIComponent(project)}/ref/latest?${qs}`)
  },

  // Every version of a /ref zone, newest first, from its modif log (retake 10).
  getRefVersions: (project: string, relPath: string) => {
    const qs = new URLSearchParams({ rel_path: relPath })
    return apiCall<{ versions: RefVersion[] }>(
      'GET', `/production/${encodeURIComponent(project)}/ref/versions?${qs}`)
  },

  // last media of each step of the given shots (Timeline preview, auto edit).
  getShotPreviews: (project: string, shots: Array<{ seq: string; shot: string; steps: string[] }>) =>
    apiCall<{ shots: Array<{ seq: string; shot: string; media: ShotPreviewMedia[] }> }>(
      'POST', `/production/${encodeURIComponent(project)}/shot-previews`, { shots }),

  // Export of the Timeline auto edit: media + .otio + .edl and/or one H.264 .mov (ffmpeg).
  exportMontage: (project: string, body: {
    name: string; dest_dir: string; fps: number; mov?: boolean; folder?: boolean
    clips: Array<{ seq: string; shot: string; frames: number; media: { step: string; label: string; rel_path: string; file: string; source?: string } | null }>
  }) =>
    apiCall<{ dir: string; mov: string | null; otio: string | null; edl: string | null; shots: number; missing: number; warnings: string[] }>(
      'POST', `/production/${encodeURIComponent(project)}/montage/export`, body, 30 * 60 * 1000),

  // Keyframe Pro (retake 09): status of this machine, open pipeline videos.
  keyframeStatus: () => apiCall<KeyframeStatus>('GET', '/review/keyframe/status', undefined, 8000),
  keyframeOpen: (project: string, items: Array<{ rel_path?: string; path?: string; label?: string }>, title = 'FLUX', siblings = true) =>
    apiCall<KeyframeOpenResult>('POST', '/review/keyframe/open', { project, items, title, siblings }),

  // Shotboard idea -> one 'retake' comment of a shot step (ADR 0083).
  addShotRetake: (project: string, body: { seq: string; shot: string; step: string; text: string }) =>
    apiCall<{ ok: boolean; comment: ProductionComment }>('POST', `/production/${encodeURIComponent(project)}/retake`, body),

  // Streamable URL for the <img>/<video> src (Range-enabled backend).
  refFileUrl: (project: string, relPath: string, name: string, scope: 'ref' | 'publish' = 'ref', rev?: number | string) => {
    const qs = new URLSearchParams({ rel_path: relPath, name, ...(scope === 'publish' ? { scope } : {}), ...(rev ? { rev: String(rev) } : {}) })
    return `${BASE_URL}/production/${encodeURIComponent(project)}/ref/file?${qs}`
  },

  // Delete one vNNN file of a /ref zone (last is re-pointed by the backend).
  deleteRefVersion: (project: string, relPath: string, name: string) =>
    apiCall<{ ok: boolean; deleted: string; last: string }>(
      'POST', `/production/${encodeURIComponent(project)}/ref/delete`, { rel_path: relPath, name }),

  // Set an older version as last (re-deposited as the next version).
  restoreRefVersion: (project: string, relPath: string, name: string) =>
    apiCall<{ ok: boolean; version: string; file: string }>(
      'POST', `/production/${encodeURIComponent(project)}/ref/restore`, { rel_path: relPath, name }),

  exportRef: (project: string, relPath: string, name: string, destPath: string) =>
    apiCall<{ ok: boolean; dest: string }>(
      'POST', `/production/${encodeURIComponent(project)}/ref/export`,
      { rel_path: relPath, name, dest_path: destPath }),
}

// A project's tokens.json (brick flux_naming, tokens.py): values only, no paths.
export interface FluxTaskTable { default: string; values: string[] }
export interface FluxTokens {
  type: string[]                          // asset types
  name: Record<string, string>            // name -> type
  step: string[]                          // asset steps
  step_shot: string[]                     // shot steps
  task: Record<string, FluxTaskTable>     // asset step -> its tasks
  task_shot: Record<string, FluxTaskTable>
  ep: string[]
  seq: Record<string, string | null>      // seq -> ep (null without episodes)
  shot: Record<string, Record<string, unknown>>   // "seq/shot" -> extra data
  custom: Record<string, unknown>
}

/** Task values of a step (its default first), from tokens.json. */
export function tasksOfStep(tokens: Partial<FluxTokens> | null | undefined, step: string, isShot = false): string[] {
  const entry = (isShot ? tokens?.task_shot : tokens?.task)?.[step]
  if (!entry) return []
  return [entry.default, ...entry.values.filter(v => v !== entry.default)].filter(Boolean)
}

// ADR 0097 entity keys of a publish (path_to_tokens, importer node, Nuke import).
// Asset: type/name, shot: [ep/]seq/shot; then step/task/variant and version (last | vNNN).
export interface FluxEntityTokens {
  type: string; name: string; ep: string; seq: string; shot: string
  step: string; task: string; variant: string; version: string
}

// USD assembler library (GET /usd/library)
// ADR 0023 + 0024: a component is created by hand; its recipe groups links (files) in
// blocks; each link names its step, how it is composed (arc), an optional choice
// name (exclusive choice in its block's variantSet) and a proxy flag.
export type UsdFileKind = 'geometry' | 'groom' | 'shader' | 'rig' | 'animation' | 'other'
export type UsdLinkArc = 'reference' | 'sublayer' | 'payload'
// choice = default choice; deferred = heavy block loaded apart (payload, ADR 0031)
export interface UsdComponentBlock { name: string; choice: string; deferred?: boolean }
export interface UsdComponentFile {
  id: string; label: string; block: string; step: string; kind: UsdFileKind; format: string
  source: 'publish' | 'manual'
  arc: UsdLinkArc; choice: string; proxy: boolean
  base?: string; task?: string; variant?: string; version?: string   // publish ("last" or vNNN)
  path?: string                                                           // manual, project-relative
  prim?: string
  targets: string[]; proxy_of: string[]; depends: string[]
  active: boolean
  // library only: what the file resolves to now / in the current component version
  resolved_version?: string | null; composed_version?: string | null; found?: boolean
}
export interface UsdComponentRecipe { blocks: UsdComponentBlock[]; steps: string[]; files: UsdComponentFile[] }
export interface UsdProposedFile {
  step: string; base: string; task: string; variant: string; version: string
  format: string; kind: UsdFileKind
  path?: string   // non-USD publish (abc, fbx...): its last, linked as a file
}
export interface UsdComponentInfo {
  name: string
  type: string | null   // type token (deep link to Production)
  tokens: Record<string, string>   // {type} (UI sort / filter)
  state: 'ok' | 'stale' | 'empty'
  version: string | null
  versions: string[]
  blocks: UsdComponentBlock[]
  steps: string[]
  files: UsdComponentFile[]
  proposed: UsdProposedFile[]   // publishes of every step not linked yet
  variant_sets: Record<string, string[]>   // of the current version (assembly instances pick in them)
  warnings: string[]
  dir: string
  last: string | null
  used_by: string[]
}
export interface UsdComponentResult {
  ok: boolean; changed: boolean; version: string | null; last?: string; warnings: string[]
}
export interface UsdAssemblyInstance {
  prim: string; asset_path: string; component: string | null; broken: boolean; follows_last: boolean
  choices: Record<string, string>   // variant set of the component -> choice picked by this instance
}
export interface UsdAssemblyInfo {
  name: string; type: string; file: string; dir: string; instances: UsdAssemblyInstance[]; broken: number
  tokens: Record<string, string>
  version: string | null      // current vNNN
  versions: string[]
  layout: string | null       // layout last published from a DCC
  layout_version: string | null   // layout vNNN pinned by the current assembly version
}
// A3 edit operations (backend assembly_v2.apply_ops).
export type UsdAssemblyOp =
  | { op: 'add'; component: string; count?: number; version?: string }
  | { op: 'remove'; name: string }
  | { op: 'duplicate'; name: string }
  | { op: 'rename'; name: string; new_name: string }
  | { op: 'relink'; name: string; component: string; version?: string }
  | { op: 'set_version'; name?: string; all?: boolean; version: string }
  | { op: 'set_choice'; name: string; set: string; choice: string }   // '' = component default
export interface UsdAssemblyEditResult { ok: boolean; changed: boolean; version: string | null; warnings: string[] }
export interface UsdLibrary {
  project: string; components: UsdComponentInfo[]; assemblies: UsdAssemblyInfo[]
  creatable: string[]      // asset NAMEs without a component (created by hand, ADR 0023)
  steps: string[]          // asset steps published in the project
  token_keys: string[]     // token categories present (type first), for sort / filter
  rules: UsdComponentRules
}
export interface UsdComponentRules {
  kinds: UsdFileKind[]
  default_kind: Record<string, UsdFileKind>          // step -> kind
  targets: Record<UsdFileKind, UsdFileKind[]>        // what a file of that kind may target
  proxy: Partial<Record<UsdFileKind, UsdFileKind[]>> // what it may stand in for as a proxy
  preview: UsdFileKind[]                             // never active in a component (ANIM)
  block_of_step?: Record<string, string>              // step -> block name (geo -> model)
}
export interface LoadTargets {
  what: 'asset' | 'decor' | 'shot' | 'layer' | 'file'
  targets: { label: string; rel_path: string; primary: boolean; what: string }[]
}
export interface UsdAssetFile {
  id: string; step: string; base: string; label?: string; task?: string; variant?: string
  resolved_version: string | null; composed_version: string | null; found: boolean; active?: boolean
}
export interface UsdAssetInfo {
  project: string; name: string; type: string | null
  component: null | {
    version: string; versions: string[]; state: 'ok' | 'stale' | 'empty'
    steps: string[]; files: UsdAssetFile[]; proposed: { step: string; base: string }[]
    warnings: string[]; last: string | null
  }
  assembly: null | {
    version: string; versions: string[]; file: string; broken: number
    instances: { prim: string; component: string | null; broken: boolean }[]
  }
  used_by: string[]
}
export interface UsdShotInfo {
  seq: string; shot: string; base: string
  state: 'none' | 'up_to_date' | 'outdated' | 'frozen'
  versions: string[]; last_version: string | null; last: string | null; rel_last: string | null
  departments: { department: string; step: string; files: string[] }[]
  range: [number, number] | null; fps: number | null; warnings: string[]
  render?: { camera: string; resolution: [number, number] }   // render layer (ADR 0060)
}
export interface MayaUsdTreeNode { name: string; path: string; type: 'group' | 'joint'; children: MayaUsdTreeNode[] }
export interface MayaUsdPreview {
  ok: boolean; preset: string; scope: string
  // model: meshes; anim: moving joints; look: materials
  items?: { name: string; path?: string; points?: number; faces?: number; uv?: boolean
            color_sets?: string[]; skinned?: boolean; token?: string; channels?: string[]
            type?: string; meshes?: number; focal?: number }[]
  // rig
  tree?: MayaUsdTreeNode[]; joints?: number; roots?: string[]
  skinned?: { name: string; joints: number }[]; controllers?: number
  sampled?: number; geometry?: number
}
export interface UsdTaskContribution {
  department: string
  label?: string          // preset name in the Publisher (model / rig / anim / look)
  what: string
  whatEn?: string         // only the front fallback table carries it
  // Which exporter writes this department: the skinned-mesh/skeleton one, or the look one.
  writer: 'light' | 'look'
  include: { geo: boolean; skel: boolean; anim: boolean; weights: boolean; uv: boolean }
}
export interface LookExportResult {
  ok: boolean; asset: string; version: string; root: string
  materials: number; bindings: number; warnings?: string[]
}
export interface UsdPrimNode {
  path: string; name: string; type: string; kind: string; purpose: string
  instanceable: boolean
  variant_sets: Record<string, { selection: string; variants: string[] }>
  arcs: { arc: string; asset: string; prim: string }[]
  children: UsdPrimNode[]
  truncated: boolean
}
// N8 "Parametres avances" (GET /settings/advanced).
export interface AdvancedProject {
  name: string; project_id: string; last_modes: string[]; warnings: string[]
  values: {
    fps: number; resolution: [number, number]; ocio_config: string; env: Record<string, string>
    usd: { meters_per_unit: number; up_axis: string }
    storage: { last_mode: Record<string, string>; last_link_threshold_gb: number }
  }
}
export interface AdvancedSwitch {
  value: boolean | number; saved: boolean | number | null; env: string; source: 'page' | 'lancement' | 'defaut'
}

export interface PublishNoteEntry {
  name: string; date: string; time: string; version: string; modification: string; user: string
}

// Crowd (A6, ADR 0022): shared skeletons and animation clips (GET /usd/crowd/compat).
export interface UsdCrowdClip {
  base: string; asset: string; clip: string; last: string
  joints: string[]; range: [number, number] | null; fps: number
}
export interface UsdCrowdCompat {
  assets: Record<string, { signature: string; joint_count: number; compatible: string[]; clips: string[] }>
  clips: UsdCrowdClip[]
}

export interface UsdComposition {
  file: string; default_prim: string
  layers: { path: string; root: boolean }[]
  tree: UsdPrimNode | null
}

// /ref versions (retake 10): one row per deposit, from the ref folder's modif log.
export interface RefVersion {
  version: string; file: string; ext: string; kind: string
  user: string; date: string; time: string
  source_name: string      // name of the dropped file
  logged: boolean          // false: file older than the log (no author / date)
  available: boolean       // file still on disk
  playable: boolean        // the renderer can show it (mov / mkv often cannot)
  latest: boolean          // what last/ is a copy of
}
export interface ShotPreviewMedia {
  step: string; rel_path: string; file: string; ext: string; kind: string
  version: string; version_file: string; version_count: number; abs_path: string
  source?: 'ref' | 'publish'      // publish = DCC publish in the step folder (no /ref drop)
}
// Keyframe Pro (retake 09, backend features/review/api.py, brick flux_review).
export interface KeyframeStatus {
  installed: boolean; exe: string; flavor: '' | 'pro' | 'mp'
  api: 'ready' | 'not_running' | 'not_licensed' | 'error'
}
export interface KeyframeOpenResult {
  mode: 'api' | 'cli' | 'none'
  code?: string
  message: string
  opened: Array<{ path: string; label?: string }>
  skipped: Array<{ path: string; label?: string; reason: string }>
  siblings?: number
}
