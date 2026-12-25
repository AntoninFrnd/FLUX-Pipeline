// types.ts — shared TypeScript types for FLUX frontend.

// One running instance of a DCC (cluster C: several can run at once, each on its
// own port in the DCC's range). Rich identity fields stay null until the DCC-side
// bridge reports them.
export interface DccInstance {
  id: string          // stable id, "<dcc>:<port>"
  dcc: string
  port: number
  connected: boolean
  pid: number | null
  scene: string | null
  version: string | null
  label: string
  // "busy": accepts the connection but does not answer in time (an export runs)
  state?: 'connected' | 'busy'
}

export interface DccStatusEntry {
  connected: boolean
  port: number
  color: string
  // Every reachable instance of this DCC. Empty when none is up. `connected`
  // above is true when this list is non-empty, and `port` is the lowest open one.
  instances?: DccInstance[]
  // Maya only: a headless ("zombie") instance holds the commandPort but never
  // accepts a connection. Present (and false) once the backend has checked.
  stuck?: boolean
  stuck_pid?: number | null
  // A1: open without the FLUX bridge listening, every instance busy, the instance the
  // backend targets (port + pid) and the chosen one that went away.
  no_bridge?: boolean
  no_bridge_count?: number   // B5: sessions running without the bridge
  busy?: boolean
  active?: { port: number; pid: number | null } | null
  active_lost?: { port: number; pid: number | null; now_pid: number | null; at: number } | null
}

export type DccStatusMap = Record<string, DccStatusEntry>

export interface ActivityEvent {
  id: string
  user: string
  action: string
  file?: string
  dest_folder?: string
  project?: string
  date: string
  time: string
  read: boolean
  // Why it concerns the current artist (GET /activity/notifications, retake 04):
  // a followed shot, a favorite task, a task assigned to them; null = project-wide only.
  reason?: 'followed_shot' | 'favorite' | 'assigned' | null
  text?: string          // what was said, for a comment
}

export interface FollowedShot { seq: string; shot: string; exists: boolean }

export interface ChatMessage {
  id: string
  user: string
  message: string
  date: string
  time: string
}

export interface ChatMention {
  id: string
  message_id: string
  to_user: string
  from_user: string
  text: string
  date: string
  time: string
  project?: string   // project whose team chat the mention was said in
  read: boolean
}

export interface FileEntry {
  name: string
  path: string
  size: number
  modified: string
  is_dir: boolean
  legacy?: boolean               // old flat Constructor file of usd/assembly (V4): never imported
  outside?: string[]             // what a USD file touches outside its department, see OutsideBadge
}

// Template library preset (RETAKES-3): a reusable model file the team links once
// and drops anywhere in the folder manager. `file` is null when the slot is empty.
export interface Preset {
  id: string
  name: string
  file: string | null
  task: string | null   // step token (or a sentinel: default, seq, shot, env, fx) this preset is assigned to
  soft: string | null   // target software key (maya, houdini, nuke…)
}

export interface Settings {
  first_launch: boolean
  workspace: string | null
  username: string | null
  // A supervisor inside another artist's account, on that project only (ADR 0087).
  sup_entry?: { project: string; user: string; by: string } | null
  theme: {
    bg: string
    surface: string
    fg: string
    accent: string
  }
  last_project: string | null
  dcc_paths: Record<string, string>
  language?: 'fr' | 'en'
  // Console log-color overrides, keyed by level (debug/info/warning/error).
  // Absent/empty means the console uses its own theme-aware defaults.
  log_colors?: Record<string, string>
}

export interface PublishPayload {
  source_path: string
  project_name: string
  description?: string
  user?: string
  target_name?: string   // composed FLUX name when the source file isn't token-named
  tx_only?: boolean      // texture: publish its .tx instead of the image
}

export interface PublishDestination {
  abs_path: string
  rel_path: string
  version: string
  sequence: boolean
  first: boolean
  live_exists: boolean
  existing: string[]
  existing_versions?: Record<string, string | null>
  more: number
  others?: string[]
}

export interface PublishResult {
  success: boolean
  dest_path: string | null
  message: string
  tx_paths?: string[] | null      // .tx written by the texture conform (switch on)
  proxy_path?: string | null      // purpose=proxy USD written at publish (switch on)
  warnings?: string[]             // why an asset or a shot did not take the publish in
}

// ── Action engine (declarative YAML actions) ───────────────────────────────
// One field the generic front form renders. Mirrors a backend ParameterBuffer
// plus the (step, command) address that locates it inside the action.
export interface ActionField {
  step:     string
  command:  string
  name:     string
  type:     string          // str | text | path | int | float | bool | select | ...
  value:    unknown
  label:    string
  tooltip:  string | null
  hide:     boolean
  ask_user: boolean
  prompt:   boolean
  status:   string
}

export interface ActionFormResponse {
  action: string
  fields: ActionField[]
}

export interface ActionPreviewResponse {
  resolved:  boolean
  dest_path: string | null
  message:   string
}

export interface HoudiniPublishPayload {
  project_name: string
  filename: string
  extension: string
  rop_node_path?: string
  is_sequence?: boolean
  frame_range?: [number, number, number]
  frame_padding?: number
  export_options?: Record<string, unknown>
  attr_filter?: { mode: 'keep' | 'remove'; names: string[] }
  description?: string
  user?: string
}

export interface HoudiniPublishResult {
  ok: boolean
  path: string
  version: number
  version_str: string
  rop_node: string
  is_sequence: boolean
  warnings?: string[]
}

export interface HoudiniState {
  selected_nodes: string[]
  selected_node_types?: Record<string, string>
  current_path: string
  frame: number
  fps: number
  hip_file: string
}

export interface ZBrushPublishPayload {
  project_name:   string
  filename:       string
  extension:      string
  export_options?: Record<string, unknown>
  description?:   string
  user?:          string
}

export interface BlenderPublishPayload {
  project_name: string
  filename:     string
  extension:    string
  selected:     boolean
  frames?:      [number, number]
  description?: string
  user?:        string
}

export interface ZBrushPublishResult {
  ok:          boolean
  path:        string
  version:     number
  version_str: string
  warnings?:   string[]
}

// ── Production Tab ───────────────────────────────────────────────────────────

export interface ProductionComment {
  id:     string
  text:   string
  author: string
  date:   string                  // ISO YYYY-MM-DD
  time:   string                  // HH:MM
  kind?:  'note' | 'retake'       // absent = answer of the artist; 'retake' feeds the home "Tes retakes"
  version?: string                // vNNN the comment is about (absent = whole task, old comments)
}

// Progress of a planning row, keyed "<step>" or "<step>|<task>" in step_details.
export interface ProductionStepDetail {
  assignee?:   string             // pipeline artist assigned to this step or task
  status?:     string             // explicit review token; completion never implies approval
  notes?:      string
  completion?: number             // 0-100
  comments?:   ProductionComment[]
  priority?:   'high' | 'low'     // absent = normal (retake 07, Production/taskPriority.ts)
}

// A planning row of an entity (ADR 0097): one step of the pipe, its known tasks.
export interface ProductionStep {
  id: string
  name: string                    // step token value (lowercase)
  order: number
  step_tokens: string[]           // step tokens (match key against publishes)
  known_tasks: string[]           // task values seen/typed for this step
  origin?: 'user' | 'auto'
  path_override?: string          // project-relative path replacing token-based matching
}

export interface ProductionAsset {
  thumbnail?: ProductionThumbnail
  dependencies?: ProductionDependency[]
  id: string
  type: string                    // char / props / env / fxrig …
  name: string
  group_id: string | null
  order: number
  origin?: 'user' | 'auto'
  steps: ProductionStep[]
  step_details?: Record<string, ProductionStepDetail>
}

export interface ProductionAssetGroup {
  id: string
  type: string
  name: string
  order: number
}

export interface ProductionSequence {
  id: string
  name: string                    // seq token value, a bare number ("010")
  label?: string                  // free-form user label (e.g. "opening bar")
  color?: string                  // user-chosen CSS color (auto-derived if absent)
  order: number
  origin?: 'user' | 'auto'
  steps: ProductionStep[]
  assets: CastingLink[]
  step_details?: Record<string, ProductionStepDetail>
  notes?: string
  locked?: ProductionLock          // 2026-09-30: blocks edits / rename / delete
}

// Lock of a sequence / shot (bricks/flux_production core/locks.py).
export interface ProductionLock { by: string; at: string }

// Casting link (ADR 0020): count = number of instances in the shot stage (name_01, name_02...),
// origin "auto" = added because an animation was published for that character.
export interface CastingLink {
  id: string
  ref: string
  count?: number
  origin?: 'user' | 'auto'
}

export interface ProductionShot {
  thumbnail?: ProductionThumbnail
  dependencies?: ProductionDependency[]
  id: string
  seq_id: string
  name: string                    // shot token value, a bare number ("0020")
  label?: string                  // free-form user label
  order: number
  origin?: 'user' | 'auto'
  inherit_steps: boolean
  inherit_assets: boolean
  steps: ProductionStep[]
  assets: CastingLink[]
  step_details?: Record<string, ProductionStepDetail>
  frame_start?: number            // shot frame range (ADR 0020), written on the shot stage
  frame_end?: number
  locked?: ProductionLock
  preview_source?: string         // department shown for this shot in the Timeline edit (group id); unset = global source
  preview_origin?: 'auto' | 'ref' | 'publish'   // origin of this shot's preview media; unset = global origin
  preview_version?: string        // vNNN of the preview media; unset = last
}

export interface ProductionState {
  tracking?: { departments: ProductionDepartment[] }
  version: number
  sequences: ProductionSequence[]
  shots:     ProductionShot[]
  assets:    ProductionAsset[]
  asset_groups: ProductionAssetGroup[]
}

export interface ProductionThumbnail { rel_path: string; file: string }
export interface ProductionDependency { entity_id: string; step?: string }
export interface ProductionDepartment {
  id: string
  name: string
  step_tokens: string[]
  scope: 'shot' | 'asset'
  active: boolean
  fixed?: boolean
  statuses: string[]
  depends_on: string[]
}

// Publish event enriched by reconcile: carries the parsed step and task for grouping.
export interface ProductionPublish {
  id: string
  user: string
  file: string
  dest_folder: string
  path?: string          // the published file, project-relative; absent when it left the disk
  date: string
  time: string
  step?: string
  task?: string          // "" when the file name gave none
  description?: string   // publish comment, from the folder's modif log
  outside?: string[]     // what a USD file touches outside its department, see OutsideBadge
}

export interface ProductionPayload {
  production: ProductionState
  publishes_by_step: Record<string, ProductionPublish[]>   // "<entity_id>|<row_id>"
  publishes_unmatched: ActivityEvent[]
  sequences_on_disk?: string[]              // seq names present on disk
  shots_on_disk?: Array<[string, string]>   // [seq_name, shot_name] pairs on disk
}


// Team calendar (brick flux_calendar, core/commitments.py, 2026-09-30).
export type CalendarStatus = 'proposed' | 'accepted' | 'in_progress' | 'done' | 'declined'
export interface CalendarHistory { at: string; by: string; action: string; start?: string; end?: string }
export interface CalendarItem {
  id: string
  title: string
  note: string
  link: string
  owner: string          // who commits
  created_by: string     // who wrote it (someone else = a proposal)
  start: string          // YYYY-MM-DD
  end: string            // YYYY-MM-DD, inclusive
  status: CalendarStatus
  created_at: string
  updated_at: string
  history: CalendarHistory[]
}

// A publish shown on the calendar (brick flux_calendar, core/publishes.py).
export interface CalendarPublish { id: string; date: string; time: string; user: string; file: string; dest_folder: string }

// GET /pipe/{project}: which provider serves each contract (backend/routers/pipe.py).
// native=false -> the project is not FLUX-native (Kitsu) or its pipe.yaml cannot be used (error).
export interface PipeInfo {
  project: string
  manifest: boolean
  providers: { entities: string; profile: string; locations: string }
  bricks: string[]   // the bricks this project uses
  native: boolean
  kitsu: { url: string; token_env: string; token_set: boolean } | null
  error: string | null
}
