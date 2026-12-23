// ProductionShot — DaVinci-style timeline with two ordered tracks.
//
// Layout:
//   ┌──────────┬───────────────────────────────────────────┐
//   │ SEQUENCE │  [ 001 ]  [ 002 ]  [ 003 ] …              │  ← taller row
//   ├──────────┼───────────────────────────────────────────┤  ← drag handle
//   │  SHOT    │  [010][020]   [010]   [010][020][030]      │  ← smaller row
//   └──────────┴───────────────────────────────────────────┘
//
// - Left column: two solid colored blocks with track name (accent color per track).
// - Right side: each row background is a darkened tint of its track color.
// - Clip content: big number ("001") + optional label under it.
// - Row heights persist in localStorage and are adjustable via a drag handle.
// - Sequences and shots are ordered by their `order` field. Newly created seqs
//   get an `order` that places them right before the next-higher SEQ number.
// - Mouse (retake 05): wheel = scroll along the edit, Shift+wheel = scroll the page,
//   Ctrl+wheel = zoom anchored under the cursor, Ctrl+Shift+wheel = row height,
//   middle-button drag = pan. "Tout voir" fits the whole edit. No on-screen help
//   (2026-10-08). Sliders stay for touch screens / no wheel. A wheel over a
//   field never moves the timeline.
// - Create (top of the toolbar) opens the Shot or Sequence form (CreateMenu).
// - Click (Tom, after retake 09): selects and shows the preview under the edit
//   (TimelinePreview: storyboard / animatic / anim ... per the Source picker, the
//   auto edit of a sequence or of the film, Keyframe Pro). The former click action
//   (Edit) and the others moved to the right-click menu.
// - Clip width = duration (2026-09-27): a shot is as wide as its frame range, a
//   sequence is the sum of its shots, the ruler counts the frames of the edit. Dragging
//   the right edge of a shot sets its duration (frame_end), the next shots follow.

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import * as Dropdown from '@radix-ui/react-dropdown-menu'
import { ArrowDownUp, Bookmark, ChevronLeft, ChevronRight, Maximize2, MoveVertical } from 'lucide-react'
import { CreateMenu, type CreateKind } from './CreateMenu'
import { TimelinePreview } from './TimelinePreview'
import { buildMontage, pickShotMedia, previewCandidates, type PreviewMedia } from './previewEdit'
import { REF_CHANGE_EVENT, usePreviewOrigin, usePreviewSource } from './previewSourceStore'
import { openInKeyframe } from '../../lib/keyframe'
import { api } from '../../api/client'
import { useProject } from '../../ProjectContext'
import { useI18n, useTr } from '../../i18n'
import type {
  ProductionSequence, ProductionShot as Shot, ProductionState,
} from '../../types'
import type { Selection } from './Production'
import { defaultSeqColor, shotColorFromSeqColor } from './util'

interface Props {
  state:           ProductionState
  setState:        (patch: (prev: ProductionState) => ProductionState) => void
  selection:       Selection
  setSelection:    (s: Selection) => void
  onEntityClicked?: () => void
  onCreate?:       (kind: CreateKind) => void
}


const isField = (el: EventTarget | null) =>
  el instanceof HTMLElement && !!el.closest('input, select, textarea, [contenteditable="true"]')

// H zoom == per-shot width. Min is intentionally tiny so a whole sequence can be
// squashed to a compact overview (shots become thin slivers); the number/label
// just clip out at small sizes.
const ZOOM_MIN = 3
const ZOOM_MAX = 260
const ZOOM_DEF = 120
const LS_ZOOM = 'flux.production.shot.zoom'
// A shot without a frame range counts this many frames; the H zoom is the width of a
// shot of that length (so the zoom keeps its old feel).
const DEFAULT_SHOT_FRAMES = 50
const DEFAULT_FRAME_START = 1001
// Ruler steps (frames): the smallest one keeping labels at least RULER_MIN_PX apart.
const RULER_STEPS = [1, 5, 10, 25, 50, 100, 250, 500, 1000, 2500, 5000]
const RULER_MIN_PX = 84   // "1050 43.8 s" fits

// Duration in seconds at the project fps: "2.5 s", "1:05" from a minute.
function formatSeconds(frames: number, fps: number): string {
  const sec = frames / (fps > 0 ? fps : 24)
  if (sec < 60) return `${sec < 10 ? sec.toFixed(1) : Math.round(sec)} s`
  const m = Math.floor(sec / 60)
  return `${m}:${String(Math.round(sec - m * 60)).padStart(2, '0')}`
}

const SEQ_ROW_DEF = 84
const SHOT_ROW_DEF = 40
const ROW_MIN = 30
const ROW_MAX = 220
const LS_SEQ_H = 'flux.production.shot.seqRowH'
const LS_SHOT_H = 'flux.production.shot.shotRowH'

const VZOOM_MIN = 0.6
const VZOOM_MAX = 3.0
const VZOOM_DEF = 1.0
const LS_VZOOM = 'flux.production.shot.vzoom'
// Preview source: shared with the Production table thumbnails (previewSourceStore.ts).

// Bookmarks are per-user (stored in User.json via /settings/user-data under
// `production.bookmarks.<project>`). Not scoped to the machine.
type BookmarkKind = 'seq' | 'shot'
interface Bookmark { kind: BookmarkKind; entityId: string }

function sanitizeBookmarks(raw: unknown): Bookmark[] {
  if (!Array.isArray(raw)) return []
  return raw.filter((b: unknown): b is Bookmark => {
    const x = b as Bookmark
    return !!x && (x.kind === 'seq' || x.kind === 'shot') && typeof x.entityId === 'string'
  })
}

async function loadBookmarksForProject(project: string): Promise<Bookmark[]> {
  if (!project) return []
  try {
    const data = await api.getUserData()
    const prod = (data.production ?? {}) as { bookmarks?: Record<string, unknown> }
    return sanitizeBookmarks(prod.bookmarks?.[project])
  } catch { return [] }
}

async function saveBookmarksForProject(project: string, list: Bookmark[]) {
  if (!project) return
  try {
    const data = await api.getUserData()
    const prod = ((data.production ?? {}) as Record<string, unknown>)
    const bookmarks = { ...(prod.bookmarks as Record<string, unknown> | undefined ?? {}), [project]: list }
    await api.setUserData({ production: { ...prod, bookmarks } })
  } catch { /* keep local optimistic state */ }
}

const HEADER_W = 118

// Duration of a shot in frames (inclusive range), DEFAULT_SHOT_FRAMES without a range.
function shotFrames(shot: Pick<Shot, 'frame_start' | 'frame_end'>): number {
  const a = shot.frame_start, b = shot.frame_end
  if (typeof a === 'number' && typeof b === 'number' && b >= a) return b - a + 1
  return DEFAULT_SHOT_FRAMES
}

function hasRange(shot: Pick<Shot, 'frame_start' | 'frame_end'>): boolean {
  return typeof shot.frame_start === 'number' && typeof shot.frame_end === 'number' && shot.frame_end >= shot.frame_start
}

// Seq / shot names are bare numbers ("010", "0020", ADR 0097): NaN for anything else.
function parseNum(name: string): number {
  return /^\d+$/.test(name) ? Number(name) : Number.NaN
}

function useLocalNumber(key: string, def: number, clampMin: number, clampMax: number): [number, (n: number) => void] {
  const [v, setV] = useState<number>(() => {
    try { const s = Number(localStorage.getItem(key)); if (!Number.isNaN(s) && s > 0) return Math.min(clampMax, Math.max(clampMin, s)) } catch { /* blocked */ }
    return def
  })
  const set = (n: number) => {
    const c = Math.min(clampMax, Math.max(clampMin, n))
    setV(c)
    try { localStorage.setItem(key, String(c)) } catch { /* blocked */ }
  }
  return [v, set]
}

export function ProductionShot({ state, setState, selection, setSelection, onEntityClicked, onCreate }: Props) {
  const { tr } = useTr()
  const { t } = useI18n()
  const { project } = useProject()

  const [pxPerBlock, setZoom] = useLocalNumber(LS_ZOOM, ZOOM_DEF, ZOOM_MIN, ZOOM_MAX)
  const [seqRowH,   setSeqRowH]  = useLocalNumber(LS_SEQ_H,  SEQ_ROW_DEF,  ROW_MIN, ROW_MAX)
  const [shotRowH,  setShotRowH] = useLocalNumber(LS_SHOT_H, SHOT_ROW_DEF, ROW_MIN, ROW_MAX)
  const [vZoom, setVZoom] = useState<number>(() => {
    try { const v = Number(localStorage.getItem(LS_VZOOM)); if (!Number.isNaN(v) && v > 0) return Math.max(VZOOM_MIN, Math.min(VZOOM_MAX, v)) } catch { /* blocked */ }
    return VZOOM_DEF
  })
  const setVZ = (v: number) => {
    const c = Math.max(VZOOM_MIN, Math.min(VZOOM_MAX, v))
    setVZoom(c)
    try { localStorage.setItem(LS_VZOOM, String(c)) } catch { /* blocked */ }
  }
  // Effective row heights (base × vertical zoom).
  const effSeqH  = Math.round(seqRowH * vZoom)
  const effShotH = Math.round(shotRowH * vZoom)

  const sequences = useMemo(
    () => [...state.sequences].sort((a, b) => a.order - b.order),
    [state.sequences],
  )
  const shotsBySeq = useMemo(() => {
    const m = new Map<string, Shot[]>()
    for (const s of state.shots) {
      const list = m.get(s.seq_id) ?? []
      list.push(s)
      m.set(s.seq_id, list)
    }
    for (const list of m.values()) list.sort((a, b) => a.order - b.order)
    return m
  }, [state.shots])

  // Widths follow the durations: pixels per frame from the H zoom (pxPerBlock = a shot of
  // DEFAULT_SHOT_FRAMES). Gaps shrink with the zoom so a squashed edit stays compact.
  const gap = pxPerBlock < 12 ? 3 : 6
  const shotGap = pxPerBlock < 12 ? 1 : 2
  const shotSquare = Math.max(24, Math.min(42, Math.round(effShotH * 0.62)))
  const pxPerFrame = pxPerBlock / DEFAULT_SHOT_FRAMES
  // Live duration while an edge is dragged (committed to Production on mouse up).
  const [resizing, setResizing] = useState<{ id: string; frames: number } | null>(null)
  // Project fps (project.json) for the seconds shown next to the frames.
  const [fps, setFps] = useState(24)
  useEffect(() => {
    let alive = true
    if (!project) return
    api.getAdvancedSettings(project)
      .then(r => { const v = Number(r.project?.values?.fps); if (alive && v > 0) setFps(v) })
      .catch(() => { /* keep 24 */ })
    return () => { alive = false }
  }, [project])
  const framesOf = (shot: Shot) => (resizing && resizing.id === shot.id ? resizing.frames : shotFrames(shot))

  // ── preview + auto edit (TimelinePreview) ─────────────────────────────────
  const [source, setSource] = usePreviewSource()
  const [origin, setOrigin] = usePreviewOrigin()
  const [montage, setMontage] = useState<{ seqId?: string } | null>(null)
  const [playingId, setPlayingId] = useState<string | null>(null)
  const [previews, setPreviews] = useState<Record<string, PreviewMedia[]>>({})
  const [previewsLoading, setPreviewsLoading] = useState(false)
  // One request for the whole edit; again when shots / tasks change or on flux:refresh.
  const previewQuery = useMemo(() => state.shots.map(shot => ({
    id: shot.id,
    seq: state.sequences.find(s => s.id === shot.seq_id)?.name ?? '',
    shot: shot.name,
    steps: previewCandidates(state, shot).map(c => c.token),
  })).filter(q => q.seq), [state])
  const previewKey = JSON.stringify(previewQuery.map(q => [q.id, q.seq, q.shot, q.steps]))
  const [refreshTick, setRefreshTick] = useState(0)
  useEffect(() => {
    const h = () => setRefreshTick(t => t + 1)
    window.addEventListener('flux:refresh', h)
    window.addEventListener(REF_CHANGE_EVENT, h)         // a /ref zone was deposited / deleted / restored
    return () => { window.removeEventListener('flux:refresh', h); window.removeEventListener(REF_CHANGE_EVENT, h) }
  }, [])
  useEffect(() => {
    let alive = true
    if (!project || previewQuery.length === 0) { setPreviews({}); return }
    setPreviewsLoading(true)
    api.getShotPreviews(project, previewQuery.map(({ seq, shot, steps }) => ({ seq, shot, steps })))
      .then(r => {
        if (!alive) return
        const map: Record<string, PreviewMedia[]> = {}
        r.shots.forEach((row, i) => { map[previewQuery[i].id] = row.media })
        setPreviews(map)
      })
      .catch(() => { if (alive) setPreviews({}) })
      .finally(() => { if (alive) setPreviewsLoading(false) })
    return () => { alive = false }
  }, [project, previewKey, refreshTick])   // eslint-disable-line react-hooks/exhaustive-deps
  const stableFrames = useCallback((shot: Shot) => shotFrames(shot), [])

  // Right-click menu of a clip (the former click actions live here).
  const [ctx, setCtx] = useState<{ kind: 'seq' | 'shot'; id: string; x: number; y: number } | null>(null)
  const openCtx = (kind: 'seq' | 'shot', id: string, x: number, y: number) => {
    setSelection({ kind, id }); setCtx({ kind, id, x, y })
  }
  const keyframeShot = (shot: Shot) => {
    const seq = state.sequences.find(s => s.id === shot.seq_id)
    const m = pickShotMedia(state, shot, previews, source, origin)
    const label = `${seq?.name ?? ''} ${shot.name}`
    if (!m) { void openInKeyframe(project || '', []); return }
    void openInKeyframe(project || '', [{ path: m.abs_path, label: `${label} · ${m.label} · ${m.version || 'live'}` }], { title: label, fallbackPath: m.abs_path })
  }
  const keyframeSeq = (seqId: string) => {
    const seq = state.sequences.find(s => s.id === seqId)
    const clips = buildMontage(state, previews, source, fps, stableFrames, seqId, origin).filter(c => c.media)
    if (clips.length === 0) { void openInKeyframe(project || '', []); return }
    void openInKeyframe(project || '', clips.map(c => ({ path: c.media!.abs_path, label: `${c.seq} ${c.shot} · ${c.media!.label} · ${c.media!.version || 'live'}` })),
      { title: seq?.name ?? 'Montage', siblings: false, fallbackPath: clips[0].media!.abs_path })
  }
  const widthOf = (frames: number) => Math.max(3, Math.round(frames * pxPerFrame))
  const shotW = pxPerBlock          // an empty sequence shows one default shot wide
  const seqFrames = sequences.map(seq => (shotsBySeq.get(seq.id) ?? []).reduce((acc, sh) => acc + framesOf(sh), 0))
  const colWidths = sequences.map(seq => {
    const shots = shotsBySeq.get(seq.id) ?? []
    const content = shots.length > 0
      ? shots.reduce((acc, sh) => acc + widthOf(framesOf(sh)), 0) + (shots.length - 1) * shotGap
      : shotW
    return content + gap
  })
  const rulerStep = RULER_STEPS.find(st => st * pxPerFrame >= RULER_MIN_PX) ?? RULER_STEPS[RULER_STEPS.length - 1]

  // Right edge of a shot: drag = new duration; the shot keeps its start (1001 if none).
  const onResizeDown = (shot: Shot, e: React.MouseEvent) => {
    e.preventDefault(); e.stopPropagation()
    const startX = e.clientX
    const startFrames = shotFrames(shot)
    let frames = startFrames
    setResizing({ id: shot.id, frames })
    const onMove = (ev: MouseEvent) => {
      frames = Math.max(1, Math.round(startFrames + (ev.clientX - startX) / pxPerFrame))
      setResizing({ id: shot.id, frames })
    }
    const onUp = () => {
      window.removeEventListener('mousemove', onMove)
      window.removeEventListener('mouseup', onUp)
      setResizing(null)
      if (frames === startFrames && hasRange(shot)) return
      setState(prev => ({
        ...prev,
        shots: prev.shots.map(sh => {
          if (sh.id !== shot.id) return sh
          const start = typeof sh.frame_start === 'number' ? sh.frame_start : DEFAULT_FRAME_START
          return { ...sh, frame_start: start, frame_end: start + frames - 1 }
        }),
      }))
    }
    window.addEventListener('mousemove', onMove)
    window.addEventListener('mouseup', onUp)
  }

  // Drag handle between the two tracks
  const dragRef = useRef<{ startY: number; startSeq: number; startShot: number } | null>(null)
  const onHandleDown = (e: React.MouseEvent) => {
    e.preventDefault()
    dragRef.current = { startY: e.clientY, startSeq: seqRowH, startShot: shotRowH }
    const onMove = (ev: MouseEvent) => {
      const d = dragRef.current
      if (!d) return
      const delta = ev.clientY - d.startY
      // Symmetric: dragging down grows SEQ, shrinks SHOT.
      setSeqRowH(d.startSeq + delta)
      setShotRowH(d.startShot - delta)
    }
    const onUp = () => {
      window.removeEventListener('mousemove', onMove)
      window.removeEventListener('mouseup', onUp)
      dragRef.current = null
    }
    window.addEventListener('mousemove', onMove)
    window.addEventListener('mouseup', onUp)
  }

  // ── bookmarks (per-user, stored in User.json) ────────────────────────────
  const [bookmarks, setBookmarks] = useState<Bookmark[]>([])
  const projectKey = project || ''
  useEffect(() => {
    let alive = true
    if (!projectKey) { setBookmarks([]); return }
    void loadBookmarksForProject(projectKey).then(list => { if (alive) setBookmarks(list) })
    return () => { alive = false }
  }, [projectKey])
  const persistBookmarks = (list: Bookmark[]) => {
    setBookmarks(list)   // optimistic
    void saveBookmarksForProject(projectKey, list)
  }
  // Compute the x coordinate (inside the scroll wrapper, after the sticky
  // HEADER_W) of a given bookmark. Returns null when the target no longer
  // exists in state.
  const scrollWrapRef = useRef<HTMLDivElement | null>(null)
  const bookmarkX = (bm: Bookmark): number | null => {
    if (bm.kind === 'seq') {
      const idx = sequences.findIndex(s => s.id === bm.entityId)
      if (idx < 0) return null
      const before = colWidths.slice(0, idx).reduce((a, b) => a + b, 0)
      return HEADER_W + 10 + before
    }
    // shot
    const shot = state.shots.find(s => s.id === bm.entityId)
    if (!shot) return null
    const seqIdx = sequences.findIndex(s => s.id === shot.seq_id)
    if (seqIdx < 0) return null
    const before = colWidths.slice(0, seqIdx).reduce((a, b) => a + b, 0)
    const shotList = shotsBySeq.get(shot.seq_id) ?? []
    const shotIdx = shotList.findIndex(s => s.id === shot.id)
    if (shotIdx < 0) return null
    const inSeq = shotList.slice(0, shotIdx).reduce((acc, sh) => acc + widthOf(framesOf(sh)) + shotGap, 0)
    return HEADER_W + 10 + before + inSeq
  }
  const bookmarkExistsFor = (kind: BookmarkKind, id: string) =>
    bookmarks.some(b => b.kind === kind && b.entityId === id)
  const toggleBookmarkOnSelection = () => {
    if (selection.kind === 'seq') {
      persistBookmarks(bookmarkExistsFor('seq', selection.id)
        ? bookmarks.filter(b => !(b.kind === 'seq' && b.entityId === selection.id))
        : [...bookmarks, { kind: 'seq', entityId: selection.id }])
    } else if (selection.kind === 'shot') {
      persistBookmarks(bookmarkExistsFor('shot', selection.id)
        ? bookmarks.filter(b => !(b.kind === 'shot' && b.entityId === selection.id))
        : [...bookmarks, { kind: 'shot', entityId: selection.id }])
    }
  }
  const bookmarkActive =
    (selection.kind === 'seq'  && bookmarkExistsFor('seq',  selection.id)) ||
    (selection.kind === 'shot' && bookmarkExistsFor('shot', selection.id))
  const canBookmark = selection.kind === 'seq' || selection.kind === 'shot'
  // Sorted x-positions (with target ids) for prev/next navigation.
  const bookmarkPositions = bookmarks
    .map(b => ({ b, x: bookmarkX(b) }))
    .filter((p): p is { b: Bookmark; x: number } => p.x !== null)
    .sort((a, b) => a.x - b.x)
  const scrollToBookmark = (x: number) => {
    const el = scrollWrapRef.current
    if (!el) return
    // Bring the bookmark just after the sticky header cell.
    el.scrollTo({ left: Math.max(0, x - HEADER_W - 6), behavior: 'smooth' })
  }
  const gotoBookmark = (dir: -1 | 1) => {
    if (bookmarkPositions.length === 0) return
    const el = scrollWrapRef.current
    const curX = (el?.scrollLeft ?? 0) + HEADER_W + 8   // small tolerance
    let next: { b: Bookmark; x: number } | undefined
    if (dir === 1) {
      next = bookmarkPositions.find(p => p.x > curX) ?? bookmarkPositions[0]
    } else {
      const prev = [...bookmarkPositions].reverse().find(p => p.x < curX - 6)
      next = prev ?? bookmarkPositions[bookmarkPositions.length - 1]
    }
    if (!next) return
    scrollToBookmark(next.x)
    // Also select the target: its preview shows under the edit (Edit = right click).
    setSelection({ kind: next.b.kind, id: next.b.entityId })
  }

  const reorderSeq = (draggedId: string, targetId: string) => {
    if (draggedId === targetId) return
    setState(prev => {
      const list = [...prev.sequences].sort((a, b) => a.order - b.order)
      const from = list.findIndex(s => s.id === draggedId)
      const to   = list.findIndex(s => s.id === targetId)
      if (from < 0 || to < 0) return prev
      const [src] = list.splice(from, 1)
      list.splice(to, 0, src)
      const orderMap = new Map(list.map((s, i) => [s.id, i]))
      return { ...prev, sequences: prev.sequences.map(s => ({ ...s, order: orderMap.get(s.id) ?? s.order })) }
    })
  }
  const reorderShot = (draggedId: string, targetId: string) => {
    if (draggedId === targetId) return
    setState(prev => {
      const src = prev.shots.find(s => s.id === draggedId)
      const dst = prev.shots.find(s => s.id === targetId)
      if (!src || !dst || src.seq_id !== dst.seq_id) return prev
      const list = prev.shots.filter(s => s.seq_id === src.seq_id).sort((a, b) => a.order - b.order)
      const from = list.findIndex(s => s.id === draggedId)
      const to   = list.findIndex(s => s.id === targetId)
      const [moved] = list.splice(from, 1)
      list.splice(to, 0, moved)
      const orderMap = new Map(list.map((s, i) => [s.id, i]))
      return { ...prev, shots: prev.shots.map(s => (orderMap.has(s.id) ? { ...s, order: orderMap.get(s.id)! } : s)) }
    })
  }

  // ── mouse navigation (retake 05) ──────────────────────────────────────────
  // Zoom anchored under the cursor: remember which frame sat under the pointer and
  // put it back there once the new width is laid out.
  const zoomAnchor = useRef<{ frame: number; px: number } | null>(null)
  const zoomRef = useRef(pxPerBlock); zoomRef.current = pxPerBlock
  const vZoomRef = useRef(vZoom); vZoomRef.current = vZoom
  useLayoutEffect(() => {
    const el = scrollWrapRef.current, a = zoomAnchor.current
    if (!el || !a) return
    zoomAnchor.current = null
    el.scrollLeft = Math.max(0, a.frame * (pxPerBlock / DEFAULT_SHOT_FRAMES) + HEADER_W + 10 - a.px)
  }, [pxPerBlock])
  const [hasTimeline, setHasTimeline] = useState(false)
  useEffect(() => { setHasTimeline(sequences.length > 0) }, [sequences.length])
  useEffect(() => {
    const el = scrollWrapRef.current
    if (!el) return
    const onWheel = (e: WheelEvent) => {
      if (isField(e.target)) return
      const delta = Math.abs(e.deltaY) >= Math.abs(e.deltaX) ? e.deltaY : e.deltaX
      if (e.ctrlKey || e.metaKey) {
        e.preventDefault()
        if (e.shiftKey) { setVZ(vZoomRef.current * (delta > 0 ? 0.9 : 1.1)); return }
        const rect = el.getBoundingClientRect()
        const px = e.clientX - rect.left
        const cur = zoomRef.current
        zoomAnchor.current = { frame: Math.max(0, (el.scrollLeft + px - HEADER_W - 10) / (cur / DEFAULT_SHOT_FRAMES)), px }
        setZoom(Math.round(cur * (delta > 0 ? 0.85 : 1 / 0.85)))
        return
      }
      if (e.shiftKey) return   // page scroll, handled by the parent scroller
      if (el.scrollWidth <= el.clientWidth) return
      e.preventDefault()
      el.scrollLeft += delta
    }
    el.addEventListener('wheel', onWheel, { passive: false })
    return () => el.removeEventListener('wheel', onWheel)
  }, [hasTimeline])   // eslint-disable-line react-hooks/exhaustive-deps
  // Middle-button drag pans the edit (horizontal) and the page (vertical).
  const startPan = (e: React.MouseEvent) => {
    if (e.button !== 1) return
    e.preventDefault()
    const el = scrollWrapRef.current
    const page = el?.closest('[data-timeline-page]') as HTMLElement | null
    if (!el) return
    const x0 = e.clientX, y0 = e.clientY, left0 = el.scrollLeft, top0 = page?.scrollTop ?? 0
    const move = (ev: MouseEvent) => {
      el.scrollLeft = left0 - (ev.clientX - x0)
      if (page) page.scrollTop = top0 - (ev.clientY - y0)
    }
    const up = () => { window.removeEventListener('mousemove', move); window.removeEventListener('mouseup', up); document.body.style.cursor = '' }
    document.body.style.cursor = 'grabbing'
    window.addEventListener('mousemove', move)
    window.addEventListener('mouseup', up)
  }
  // Back to the whole edit: the zoom that fits every frame in the visible width.
  const fitAll = () => {
    const el = scrollWrapRef.current
    const total = seqFrames.reduce((a, b) => a + b, 0)
    if (!el || total <= 0) return
    const avail = el.clientWidth - HEADER_W - 24 - sequences.length * gap
    setZoom(Math.floor(Math.max(1, avail) / total * DEFAULT_SHOT_FRAMES))
    el.scrollLeft = 0
  }

  return (
    <div data-timeline-page style={{ padding: '14px 16px', display: 'flex', flexDirection: 'column', gap: 12, minHeight: '100%' }}
         onClick={(e) => { if (e.target === e.currentTarget) setSelection({ kind: 'none' }) }}>
      {/* Toolbar: Create first, then view controls */}
      <div style={{ display: 'flex', alignItems: 'center', gap: 14, flexWrap: 'wrap' }}>
        {onCreate && <div className="production-timeline-toolbar"><CreateMenu mode="shot" hasSequences={sequences.length > 0} onCreate={onCreate} /></div>}
        <div style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
          <ArrowDownUp size={11} strokeWidth={1.75} color="var(--ink-3)" style={{ transform: 'rotate(90deg)' }} />
          <span className="cap" style={{ fontSize: 10.5, letterSpacing: '0.08em', color: 'var(--ink-3)' }}>H</span>
          <input type="range" min={ZOOM_MIN} max={ZOOM_MAX} step={1} value={pxPerBlock}
                 onChange={e => setZoom(Number(e.target.value))} style={{ width: 140, accentColor: 'var(--accent)' }} />
          <span style={{ fontFamily: 'var(--mono)', fontSize: 11, color: 'var(--ink-3)', minWidth: 34 }}>{pxPerBlock}px</span>
        </div>
        <div style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
          <MoveVertical size={11} strokeWidth={1.75} color="var(--ink-3)" />
          <span className="cap" style={{ fontSize: 10.5, letterSpacing: '0.08em', color: 'var(--ink-3)' }}>V</span>
          <input type="range" min={VZOOM_MIN} max={VZOOM_MAX} step={0.05} value={vZoom}
                 onChange={e => setVZ(Number(e.target.value))} style={{ width: 140, accentColor: 'var(--accent)' }} />
          <span style={{ fontFamily: 'var(--mono)', fontSize: 11, color: 'var(--ink-3)', minWidth: 34 }}>{Math.round(vZoom * 100)}%</span>
        </div>

        <button onClick={fitAll} disabled={sequences.length === 0} title={tr('Tout voir', 'See all')}
          style={{ ..._zoomBtn, width: 'auto', padding: '0 8px', gap: 5, fontSize: 11 }}>
          <Maximize2 size={11} strokeWidth={2} /> {tr('Tout voir', 'See all')}
        </button>

        {/* Bookmarks */}
        <div style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
          <button
            onClick={() => gotoBookmark(-1)}
            disabled={bookmarkPositions.length === 0}
            title={tr('Bookmark précédent', 'Previous bookmark')}
            style={{ ..._zoomBtn, opacity: bookmarkPositions.length === 0 ? 0.4 : 1 }}
          ><ChevronLeft size={12} strokeWidth={2} /></button>
          <button
            onClick={() => gotoBookmark(1)}
            disabled={bookmarkPositions.length === 0}
            title={tr('Bookmark suivant', 'Next bookmark')}
            style={{ ..._zoomBtn, opacity: bookmarkPositions.length === 0 ? 0.4 : 1 }}
          ><ChevronRight size={12} strokeWidth={2} /></button>
          <button
            onClick={toggleBookmarkOnSelection}
            disabled={!canBookmark}
            title={
              !canBookmark
                ? tr('Sélectionne une séquence ou un shot pour poser un bookmark', 'Select a sequence or a shot to set a bookmark')
                : bookmarkActive ? tr('Retirer le bookmark', 'Remove the bookmark') : tr('Poser un bookmark', 'Set a bookmark')
            }
            style={{
              ..._zoomBtn,
              width: 26,
              background: bookmarkActive ? 'var(--accent-soft)' : 'var(--paper-2)',
              color: bookmarkActive ? 'var(--accent-hi)' : (canBookmark ? 'var(--ink-2)' : 'var(--ink-4)'),
              opacity: canBookmark ? 1 : 0.55,
              borderColor: bookmarkActive ? 'var(--rule-3)' : 'var(--rule-2)',
            }}
          >
            <Bookmark size={12} strokeWidth={2}
                      fill={bookmarkActive ? 'var(--accent)' : 'none'} />
          </button>
          <span style={{ fontFamily: 'var(--mono)', fontSize: 11, color: 'var(--ink-4)', minWidth: 18, textAlign: 'right' }}>
            {bookmarks.length || ''}
          </span>
        </div>
      </div>

      {sequences.length === 0 && (
        <div style={{ padding: '32px 4px', fontSize: 11, color: 'var(--ink-4)' }}>
          {t('prod.emptyTimeline')}
        </div>
      )}

      {sequences.length > 0 && (() => {
        const contentW = colWidths.reduce((a, b) => a + b, 0) + 20 /* padding */
        return (
        <div style={{
          border: '1px solid var(--rule)', borderRadius: 8, overflow: 'hidden',
          background: 'var(--paper)',
          boxShadow: 'var(--shadow-xs)',
        }}>
          {/* Single horizontal scroll container. Header cells stick to the left
              via position:sticky so they stay visible while the lanes scroll. */}
          <div ref={scrollWrapRef} className="timeline-scroll" onMouseDown={startPan} style={{ overflowX: 'scroll', overflowY: 'hidden', position: 'relative' }}>
            <div style={{ minWidth: HEADER_W + contentW, display: 'flex', flexDirection: 'column', position: 'relative' }}>
              {/* Bookmark overlay — vertical markers spanning ruler + tracks */}
              {bookmarkPositions.map((p, i) => (
                <div key={i} style={{
                  position: 'absolute', top: 0, bottom: 0, left: p.x,
                  width: 0, borderLeft: '2px solid var(--rule-3)',
                  pointerEvents: 'none', zIndex: 4, opacity: 0.85,
                }}>
                  <div style={{
                    position: 'absolute', top: 2, left: -8,
                    width: 16, height: 14, display: 'flex', alignItems: 'center', justifyContent: 'center',
                    borderRadius: 3, background: 'var(--accent)', color: 'var(--paper)',
                    boxShadow: '0 1px 3px rgba(0,0,0,0.3)',
                  }}>
                    <Bookmark size={8} strokeWidth={2.4} fill="var(--paper)" />
                  </div>
                </div>
              ))}
              {/* Ruler row */}
              <div style={{ display: 'flex', alignItems: 'stretch', height: 36,
                            borderBottom: '1px solid var(--rule)', background: 'var(--paper-2)' }}>
                <div style={{
                  width: HEADER_W, flexShrink: 0,
                  position: 'sticky', left: 0, zIndex: 3,
                  borderRight: '1px solid var(--rule)',
                  background: 'var(--paper-2)',
                  display: 'flex', alignItems: 'center', padding: '0 12px',
                  fontFamily: 'var(--sans)', fontSize: 11.5, fontWeight: 600,
                  letterSpacing: '0.1em', textTransform: 'uppercase', color: 'var(--ink-2)',
                }}>Timeline</div>
                <div style={{ display: 'flex', padding: '0 10px' }}>
                  {sequences.map((seq, i) => {
                    const num = parseNum(seq.name)
                    const label = Number.isNaN(num) ? seq.name : seq.name
                    // Frames of the edit before this sequence: the ruler runs over the whole edit.
                    const f0 = seqFrames.slice(0, i).reduce((acc, n) => acc + n, 0)
                    const shots = shotsBySeq.get(seq.id) ?? []
                    // frame of the edit -> x in this column, following the shot widths + gaps.
                    const xOf = (f: number) => {
                      let x = 0, acc = f0
                      for (const sh of shots) {
                        const fr = framesOf(sh)
                        if (f <= acc + fr) return x + Math.round((f - acc) * pxPerFrame)
                        x += widthOf(fr) + shotGap; acc += fr
                      }
                      return x
                    }
                    const ticks: number[] = []
                    if (shots.length) {
                      for (let f = Math.ceil(f0 / rulerStep) * rulerStep; f <= f0 + seqFrames[i]; f += rulerStep) ticks.push(f)
                    }
                    return (
                      <div key={seq.id} title={tr(`${seq.name} : ${seqFrames[i]} images, ${formatSeconds(seqFrames[i], fps)} à ${fps} fps`, `${seq.name}: ${seqFrames[i]} frames, ${formatSeconds(seqFrames[i], fps)} to ${fps} fps`)} style={{
                        width: colWidths[i] - gap, marginRight: gap, position: 'relative', overflow: 'hidden',
                        borderLeft: i === 0 ? 'none' : '2px solid var(--rule-3)',
                        fontFamily: 'var(--mono)', fontSize: 11, color: 'var(--ink-2)',
                      }}>
                        <span style={{
                          position: 'absolute', top: 2, left: 5, fontFamily: 'var(--sans)', fontSize: 11,
                          fontWeight: 700, color: 'var(--ink)', letterSpacing: '0.04em', whiteSpace: 'nowrap',
                        }}>
                          {label}
                          {shots.length > 0 && (
                            <span style={{ fontWeight: 500, color: 'var(--ink-3)' }}>
                              {' '}· {seqFrames[i]} f · {formatSeconds(seqFrames[i], fps)}
                            </span>
                          )}
                        </span>
                        {ticks.map(f => (
                          <div key={f} style={{ position: 'absolute', left: xOf(f), bottom: 0, height: 13, borderLeft: '1px solid var(--ink-3)' }}>
                            <span style={{ position: 'absolute', left: 3, bottom: 1, lineHeight: 1, whiteSpace: 'nowrap', fontWeight: 600 }}>
                              {f}
                              <span style={{ fontWeight: 400, color: 'var(--ink-4)', fontSize: 10.5 }}> {formatSeconds(f, fps)}</span>
                            </span>
                          </div>
                        ))}
                      </div>
                    )
                  })}
                </div>
              </div>

              {/* SEQ row */}
              <TrackRow
                title={tr('Séquence', 'Sequence')}
                subtitle={`${sequences.length} clip${sequences.length > 1 ? 's' : ''}`}
                color="var(--prod-seq)"
                height={effSeqH}
                colWidths={colWidths}
                gap={gap}
              >
                <div style={{ display: 'flex', padding: '0 10px', gap, alignItems: 'center', height: '100%' }}>
                  {sequences.map((seq, i) => {
                    const shotCount = shotsBySeq.get(seq.id)?.length ?? 0
                    return (
                      <SeqClip
                        key={seq.id}
                        seq={seq}
                        width={colWidths[i] - gap}
                        height={effSeqH - 18}
                        active={selection.kind === 'seq' && selection.id === seq.id}
                        onClick={() => { setSelection({ kind: 'seq', id: seq.id }); setMontage(null) }}
                        onContextMenu={(x, y) => openCtx('seq', seq.id, x, y)}
                        onDragStart={e => {
                          e.dataTransfer.effectAllowed = 'move'
                          e.dataTransfer.setData('text/flux-seq-id', seq.id)
                        }}
                        onDrop={e => {
                          const from = e.dataTransfer.getData('text/flux-seq-id')
                          if (from && from !== seq.id) { e.preventDefault(); reorderSeq(from, seq.id) }
                        }}
                        shotCount={shotCount}
                      />
                    )
                  })}
                </div>
              </TrackRow>

              {/* Vertical drag handle between tracks */}
              <div
                onMouseDown={onHandleDown}
                title={tr('Redimensionner les rangées', 'Resize the rows')}
                style={{
                  height: 3, cursor: 'ns-resize',
                  background: 'var(--rule)',
                  transition: 'background 0.1s',
                }}
                onMouseEnter={e => (e.currentTarget.style.background = 'var(--accent)')}
                onMouseLeave={e => (e.currentTarget.style.background = 'var(--rule)')}
              />

              {/* SHOT row */}
              <TrackRow
                title="Shot"
                subtitle={`${state.shots.length} clip${state.shots.length > 1 ? 's' : ''}`}
                color="var(--prod-shot)"
                height={effShotH}
                colWidths={colWidths}
                gap={gap}
                noBottomBorder
              >
                <div style={{ display: 'flex', padding: '0 10px', gap, alignItems: 'center', height: '100%' }}>
                  {sequences.map((seq, i) => {
                    const shots = shotsBySeq.get(seq.id) ?? []
                    const cellW = colWidths[i] - gap
                    const seqCol = effectiveSeqColor(seq)
                    return (
                      <div key={seq.id} style={{ width: cellW, display: 'flex', gap: shotGap, alignItems: 'center' }}>
                        {shots.map(shot => (
                          <ShotClip
                            key={shot.id}
                            shot={shot}
                            frames={framesOf(shot)}
                            fps={fps}
                            onResizeDown={e => { if (!(shot.locked || seq.locked)) onResizeDown(shot, e) }}
                            locked={!!(shot.locked || seq.locked)}
                            width={widthOf(framesOf(shot))}
                            height={shotSquare}
                            seqColor={seqCol}
                            active={selection.kind === 'shot' && selection.id === shot.id}
                            playing={playingId === shot.id}
                            hasMedia={(previews[shot.id] ?? []).length > 0}
                            onClick={() => { setSelection({ kind: 'shot', id: shot.id }); setMontage(null) }}
                            onContextMenu={(x, y) => openCtx('shot', shot.id, x, y)}
                            onDragStart={e => {
                              e.dataTransfer.effectAllowed = 'move'
                              e.dataTransfer.setData('text/flux-shot-id', shot.id)
                            }}
                            onDrop={e => {
                              const from = e.dataTransfer.getData('text/flux-shot-id')
                              if (from && from !== shot.id) { e.preventDefault(); reorderShot(from, shot.id) }
                            }}
                          />
                        ))}
                      </div>
                    )
                  })}
                </div>
              </TrackRow>
            </div>
          </div>
        </div>
        )
      })()}

      {sequences.length > 0 && (
        <TimelinePreview project={project || ''} state={state} selection={selection} previews={previews} loading={previewsLoading} rev={refreshTick}
          source={source} setSource={setSource} origin={origin} setOrigin={setOrigin} fps={fps} framesOf={stableFrames}
          montage={montage} setMontage={setMontage} onPlayingShot={setPlayingId}
          setShotSource={(id, group) => setState(prev => ({ ...prev, shots: prev.shots.map(s => s.id === id ? { ...s, preview_source: group || undefined } : s) }))}
          setShotPreview={(id, patch) => setState(prev => ({ ...prev, shots: prev.shots.map(s => s.id === id ? { ...s, ...patch } : s) }))} />
      )}

      <Dropdown.Root open={!!ctx} onOpenChange={o => { if (!o) setCtx(null) }} modal={false}>
        {createPortal(<Dropdown.Trigger tabIndex={-1} aria-hidden style={{ position: 'fixed', left: ctx?.x ?? 0, top: ctx?.y ?? 0, width: 1, height: 1, opacity: 0, pointerEvents: 'none' }} />, document.body)}
        <Dropdown.Portal><Dropdown.Content className="production-context-menu" align="start" collisionPadding={10}>
          {ctx && (() => {
            const shot = ctx.kind === 'shot' ? state.shots.find(s => s.id === ctx.id) : undefined
            const seqId = shot ? shot.seq_id : ctx.id
            const seq = state.sequences.find(s => s.id === seqId)
            const marked = bookmarkExistsFor(ctx.kind, ctx.id)
            return <>
              <Dropdown.Label className="production-menu-artist">{shot ? `${seq?.name ?? ''} ${shot.name}` : seq?.name}</Dropdown.Label>
              <Dropdown.Item className="production-menu-item" onSelect={() => onEntityClicked?.()}>{tr('Éditer', 'Edit')}</Dropdown.Item>
              <Dropdown.Item className="production-menu-item" onSelect={() => setMontage({ seqId })}>{tr('Montage de', 'Edit of')} {seq?.name}</Dropdown.Item>
              {shot && <Dropdown.Item className="production-menu-item" onSelect={() => keyframeShot(shot)}>{tr('Ouvrir dans Keyframe Pro', 'Open in Keyframe Pro')}</Dropdown.Item>}
              <Dropdown.Item className="production-menu-item" onSelect={() => keyframeSeq(seqId)}>{tr('Montage de', 'Edit of')} {seq?.name} {tr('dans Keyframe Pro', 'in Keyframe Pro')}</Dropdown.Item>
              <Dropdown.Item className="production-menu-item" onSelect={() => persistBookmarks(marked
                ? bookmarks.filter(b => !(b.kind === ctx.kind && b.entityId === ctx.id))
                : [...bookmarks, { kind: ctx.kind, entityId: ctx.id }])}>{marked ? tr('Retirer le bookmark', 'Remove the bookmark') : tr('Poser un bookmark', 'Set a bookmark')}</Dropdown.Item>
            </>
          })()}
        </Dropdown.Content></Dropdown.Portal>
      </Dropdown.Root>
    </div>
  )
}

// ── track row (ApexGantt-style: flat lane + light column dividers) ──────────
function TrackRow({ title, color, subtitle, height, children, colWidths, gap, noBottomBorder }: {
  title:      string
  color:      string
  subtitle?:  string
  height:     number
  children:   React.ReactNode
  colWidths?: number[]
  gap?:       number
  noBottomBorder?: boolean
}) {
  return (
    <div style={{
      display: 'flex', alignItems: 'stretch',
      minHeight: height, height,
      borderBottom: noBottomBorder ? 'none' : '1px solid var(--rule)',
    }}>
      {/* left header — small colored dot + label + subtitle (sticky) */}
      <div style={{
        width: HEADER_W, flexShrink: 0,
        position: 'sticky', left: 0, zIndex: 3,
        display: 'flex', alignItems: 'center', gap: 8,
        padding: '0 12px',
        background: 'var(--paper-2)',
        borderRight: '1px solid var(--rule)',
      }}>
        <span style={{
          width: 8, height: 8, borderRadius: '50%',
          background: color, flexShrink: 0,
          boxShadow: `0 0 0 2px color-mix(in oklch, ${color} 22%, transparent)`,
        }} />
        <div style={{ display: 'flex', flexDirection: 'column', minWidth: 0 }}>
          <span style={{
            fontFamily: 'var(--sans)', fontWeight: 600,
            fontSize: 12, color: 'var(--ink)',
          }}>{title}</span>
          {subtitle && (
            <span style={{
              fontFamily: 'var(--sans)', fontWeight: 500,
              fontSize: 10.5, color: 'var(--ink-4)', marginTop: 1,
            }}>{subtitle}</span>
          )}
        </div>
      </div>
      {/* right lane — flat paper bg with subtle column dividers */}
      <div style={{
        flex: 1, minWidth: 0,
        background: 'var(--paper)',
        position: 'relative',
      }}>
        {/* column dividers (drawn as an absolutely-positioned strip so they don't collide with the flex children) */}
        {colWidths && colWidths.length > 1 && (
          <div style={{
            position: 'absolute', top: 0, bottom: 0, left: 10, pointerEvents: 'none',
            display: 'flex',
          }}>
            {colWidths.slice(0, -1).map((w, i) => (
              <div key={i} style={{
                width: w, marginRight: (gap ?? 6),
                borderRight: '1px dashed var(--rule)',
                opacity: 0.7,
              }} />
            ))}
          </div>
        )}
        {children}
      </div>
    </div>
  )
}

// Effective color for a seq: user override else deterministic default.
const effectiveSeqColor = (seq: ProductionSequence): string =>
  seq.color || defaultSeqColor(seq.id || seq.name)

// ── seq clip ─────────────────────────────────────────────────────────────────
// The timeline is purely visual now: sequences and shots are created/deleted
// from the Edit menu, never by resizing a clip. So a seq clip is just a draggable
// (reorder) colored block — no right-edge grip.
function SeqClip({ seq, width, height, active, onClick, onContextMenu, onDragStart, onDrop, shotCount }: {
  seq:         ProductionSequence
  width:       number
  height:      number
  active:      boolean
  onClick:     () => void
  onContextMenu: (x: number, y: number) => void
  onDragStart: React.DragEventHandler
  onDrop:      React.DragEventHandler
  shotCount:   number
}) {
  const { tr } = useTr()
  const num = parseNum(seq.name)
  const numStr = Number.isNaN(num) ? seq.name : seq.name
  const seqColor = effectiveSeqColor(seq)

  return (
    <Clip
      width={width} height={height}
      color={seqColor}
      big={numStr}
      small={seq.label || ''}
      active={active}
      onClick={onClick}
      onContextMenu={onContextMenu}
      onDragStart={onDragStart}
      onDrop={onDrop}
      acceptType="text/flux-seq-id"
      title={`${seq.name}${seq.label ? ` — ${seq.label}` : ''} · ${shotCount} shot${shotCount > 1 ? 's' : ''}${seq.locked ? tr(' · verrouillée', ' · locked') : ''}`}
      badge={seq.locked ? 'LOCK' : undefined}
    />
  )
}

function ShotClip({ shot, frames, fps, onResizeDown, width, height, active, playing, hasMedia, onClick, onContextMenu, onDragStart, onDrop, seqColor, locked }: {
  playing:     boolean              // current shot of the montage being played
  hasMedia:    boolean              // something published in Production to preview
  onContextMenu: (x: number, y: number) => void
  shot:        Shot
  locked:      boolean              // own lock or its sequence's: no resize (2026-09-30)
  frames:      number
  fps:         number
  onResizeDown: (e: React.MouseEvent) => void
  width:       number
  height:      number
  active:      boolean
  onClick:     () => void
  onDragStart: React.DragEventHandler
  onDrop:      React.DragEventHandler
  seqColor:    string
}) {
  const { tr } = useTr()
  const num = parseNum(shot.name)
  const numStr = Number.isNaN(num) ? shot.name : shot.name
  // Shots that override (don't inherit tasks or assets from the parent seq)
  // get a distinct fill — accent hue instead of the seq-derived color.
  const override = !shot.inherit_steps || !shot.inherit_assets
  const base = shotColorFromSeqColor(seqColor)
  const range = hasRange(shot) ? `${shot.frame_start}-${shot.frame_end}` : tr('sans plage, défaut', 'no range, default')
  return (
    <Clip
      width={width} height={height}
      color={override ? 'var(--accent-hi)' : base}
      big={numStr}
      small={`${shot.label ? `${shot.label} · ` : ''}${frames} f · ${formatSeconds(frames, fps)}`}
      onResizeDown={onResizeDown}
      active={active}
      playing={playing}
      dot={hasMedia}
      onClick={onClick}
      onContextMenu={onContextMenu}
      onDragStart={onDragStart}
      onDrop={onDrop}
      acceptType="text/flux-shot-id"
      title={
        `${shot.name}${shot.label ? ` — ${shot.label}` : ''}\n${frames} images, ${formatSeconds(frames, fps)} (${range})` +
        (hasMedia ? tr('\nAperçu disponible', '\nPreview available') : tr('\nRien de publié en Production', '\nNothing published in Production')) +
        tr('\nBord droit : glisser pour changer la durée', '\nRight edge: drag to change the duration') +
        (override ? '\nOverrides seq' : '') +
        (locked ? tr('\nVerrouillé', '\nLocked') : '')
      }
      badge={locked ? 'LOCK' : override ? 'OVR' : undefined}
    />
  )
}

// ── generic clip (big number, optional label under) ─────────────────────────
function Clip({ width, height, color, big, small, active, playing, dot, onClick, onContextMenu, onDragStart, onDrop, acceptType, title, badge, onResizeDown }: {
  onResizeDown?: (e: React.MouseEvent) => void
  playing?:    boolean
  dot?:        boolean
  onContextMenu: (x: number, y: number) => void
  width:       number
  height:      number
  color:       string
  big:         string
  small:       string
  active:      boolean
  onClick:     () => void
  onDragStart: React.DragEventHandler
  onDrop:      React.DragEventHandler
  acceptType:  string
  title:       string
  badge?:      string
}) {
  const { tr } = useTr()
  const [dragOver, setDragOver] = useState(false)
  // A press on the resize grip must not start the reorder drag of the clip.
  const resizingRef = useRef(false)
  const bigFs = Math.max(9, Math.min(30, Math.round(height * 0.34)))
  const smallFs = Math.max(8, Math.min(18, Math.round(height * 0.22)))
  // Text only when it fits: a narrow clip is a plain colored bar (name in the tooltip),
  // never a cut number spilling over its neighbours.
  const pad = width >= 36 ? 8 : width >= 16 ? 2 : 0
  const showBig = width - 2 * pad >= Math.ceil(big.length * bigFs * 0.62)
  const showSmall = showBig && width - 2 * pad >= 3 * smallFs
  return (
    <div
      draggable
      onDragStart={e => { if (resizingRef.current) { e.preventDefault(); return } onDragStart(e) }}
      onDragOver={e => {
        if (!e.dataTransfer.types.includes(acceptType)) return
        e.preventDefault(); e.dataTransfer.dropEffect = 'move'
        setDragOver(true)
      }}
      onDragLeave={() => setDragOver(false)}
      onDrop={e => { setDragOver(false); onDrop(e) }}
      onClick={(e) => { e.stopPropagation(); onClick() }}
      onContextMenu={e => { e.preventDefault(); e.stopPropagation(); onContextMenu(e.clientX, e.clientY) }}
      tabIndex={0}
      onKeyDown={e => {
        if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onClick() }
        else if (e.key === 'ContextMenu' || (e.shiftKey && e.key === 'F10')) {
          e.preventDefault(); const r = e.currentTarget.getBoundingClientRect(); onContextMenu(r.left, r.bottom)
        }
      }}
      title={title}
      style={{
        // border-box so the given width INCLUDES padding/border — otherwise each
        // clip renders ~16px wider than `width`, and the shot row overflows past
        // the sequence clip (their widths both derive from the same colWidths).
        width, height, minWidth: width, flexShrink: 0, boxSizing: 'border-box',
        display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center',
        borderRadius: width >= 12 ? 5 : 2,
        background: color,
        color: 'var(--paper)',
        border: `1px solid color-mix(in oklch, ${color} 75%, black 20%)`,
        outline: active
          ? '2px solid var(--accent)'
          : playing ? '2px solid var(--ink)' : dragOver ? '2px dashed var(--accent-hi)' : 'none',
        outlineOffset: active ? 1 : 0,
        boxShadow: active
          ? `0 0 0 3px color-mix(in oklch, var(--accent) 22%, transparent)`
          : 'none',
        fontFamily: 'var(--sans)',
        cursor: 'pointer', userSelect: 'none',
        overflow: 'hidden', padding: `4px ${pad}px`,
        transition: 'filter 0.12s, box-shadow 0.15s',
        position: 'relative', zIndex: 1,
      }}
      onMouseEnter={e => (e.currentTarget.style.filter = 'brightness(1.08)')}
      onMouseLeave={e => (e.currentTarget.style.filter = 'brightness(1)')}
    >
      {badge && showBig && (
        <span style={{
          position: 'absolute', top: 3, right: 4,
          fontFamily: 'var(--mono)', fontSize: 9, fontWeight: 700,
          padding: '1px 4px', borderRadius: 3,
          background: 'rgba(0,0,0,0.35)', color: 'var(--paper)',
          letterSpacing: '0.06em', pointerEvents: 'none',
        }}>{badge}</span>
      )}
      {dot && width >= 14 && (
        <span aria-hidden style={{
          position: 'absolute', left: 4, top: 4, width: 5, height: 5, borderRadius: '50%',
          background: 'var(--paper)', opacity: 0.9, pointerEvents: 'none',
        }} />
      )}
      {onResizeDown && width >= 8 && (
        <div
          title={tr('Glisser : durée du shot', 'Drag: shot duration')}
          onMouseDown={e => {
            resizingRef.current = true
            const release = () => { resizingRef.current = false; window.removeEventListener('mouseup', release) }
            window.addEventListener('mouseup', release)
            onResizeDown(e)
          }}
          onClick={e => e.stopPropagation()}
          style={{
            position: 'absolute', top: 0, right: 0, bottom: 0, width: 6, cursor: 'ew-resize', zIndex: 2,
            background: 'linear-gradient(90deg, transparent, rgba(0,0,0,0.28))',
          }}
        />
      )}
      {showBig && <span style={{
        fontWeight: 600, fontSize: bigFs, lineHeight: 1, letterSpacing: 0, whiteSpace: 'nowrap',
      }}>{big}</span>}
      {small && showSmall && (
        <span style={{
          marginTop: 2, fontSize: smallFs, fontWeight: 500, letterSpacing: 0,
          opacity: 0.92, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap',
          maxWidth: '100%', textAlign: 'center',
        }}>{small}</span>
      )}
    </div>
  )
}

const _zoomBtn: React.CSSProperties = {
  width: 22, height: 22, borderRadius: 4, border: '1px solid var(--rule-2)',
  background: 'var(--paper-2)', color: 'var(--ink-2)', cursor: 'pointer',
  display: 'inline-flex', alignItems: 'center', justifyContent: 'center',
}
