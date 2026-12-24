// useProduction — load, reconcile-refresh, and debounced-save the production
// store for the active project. Also indexes `publishes_by_step` for the UI.

import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../api/client'
import { toast } from 'sonner'
import type {
  ProductionPayload, ProductionPublish, ProductionState,
} from '../types'
import { useTr } from '../i18n'

const EMPTY_STATE: ProductionState = {
  version: 1,
  sequences: [],
  shots: [],
  assets: [],
  asset_groups: [],
}

export interface UseProductionResult {
  state: ProductionState
  setState: (patch: (prev: ProductionState) => ProductionState) => void
  publishesByTask: Record<string, ProductionPublish[]>
  publishesUnmatched: number
  sequencesOnDisk: Set<string>
  shotsOnDisk: Set<string>            // "SEQxxx|SHOTxxx"
  loading: boolean
  reload: () => Promise<void>
}

/** Set by the mounted Production page: flush its pending save, reload from the server. */
export const productionSync: { flush: () => Promise<void>; reload: () => Promise<void> } = {
  flush: async () => {},
  reload: async () => {},
}

export function useProduction(project: string | null | undefined): UseProductionResult {
  const { tr } = useTr()
  const [state, setStateRaw]         = useState<ProductionState>(EMPTY_STATE)
  const [publishesByTask, setPublishesByTask] = useState<Record<string, ProductionPublish[]>>({})
  const [publishesUnmatched, setPublishesUnmatched] = useState<number>(0)
  const [sequencesOnDisk, setSequencesOnDisk] = useState<Set<string>>(new Set())
  const [shotsOnDisk, setShotsOnDisk] = useState<Set<string>>(new Set())
  const [loading, setLoading]        = useState(false)
  const loaded                       = useRef(false)
  // The state as the server gave it: showing it is not an edit, so it is never saved back.
  const fromServer                   = useRef<ProductionState>(EMPTY_STATE)
  const projectRef                   = useRef<string | null | undefined>(project)

  // Last ETag of GET /production/{project} (reset on project change). 304 = server unchanged
  // vs the copy we hold, so state is kept as is. Cleared after every PUT and on errors.
  const etagRef                      = useRef<string | undefined>(undefined)
  const burst = useRef<{ timer: ReturnType<typeof setTimeout>; waiters: Array<() => void> } | null>(null)

  // `force` skips If-None-Match (locked_kept: the server rejected our edits, so our state
  // differs from the server even though its ETag did not move).
  const reload = useCallback(async (force = false) => {
    if (!project) return
    if (force) etagRef.current = undefined
    setLoading(true)
    try {
      const c = await api.getProductionConditional(project, etagRef.current)
      if (projectRef.current !== project) return
      if (c.notModified || !c.data) return
      etagRef.current = c.etag
      const r: ProductionPayload = c.data
      fromServer.current = r.production
      setStateRaw(r.production)
      setPublishesByTask(r.publishes_by_step || {})
      setPublishesUnmatched((r.publishes_unmatched || []).length)
      setSequencesOnDisk(new Set(r.sequences_on_disk || []))
      setShotsOnDisk(new Set((r.shots_on_disk || []).map(([sq, sh]) => `${sq}|${sh}`)))
      loaded.current = true
    } catch {
      // backend down / project gone — leave empty state so UI never explodes
      // and never save that empty state over the real one.
      etagRef.current = undefined
      loaded.current = false
      setStateRaw(EMPTY_STATE)
      setPublishesByTask({})
      setPublishesUnmatched(0)
      setSequencesOnDisk(new Set())
      setShotsOnDisk(new Set())
    } finally {
      setLoading(false)
    }
  }, [project])

  // (Re)load whenever the active project changes; guard against a stale response
  // clobbering a newer project's state.
  useEffect(() => {
    projectRef.current = project
    loaded.current = false
    etagRef.current = undefined
    if (burst.current) { clearTimeout(burst.current.timer); burst.current.waiters.forEach(w => w()); burst.current = null }
    if (!project) {
      setStateRaw(EMPTY_STATE)
      setPublishesByTask({})
      setPublishesUnmatched(0)
      setSequencesOnDisk(new Set())
      setShotsOnDisk(new Set())
      return
    }
    void reload()
  }, [project, reload])

  // Trailing coalescing: refresh events / sync reloads within 300 ms trigger a single reload.
  const reloadCoalesced = useCallback((): Promise<void> => new Promise<void>(resolve => {
    if (burst.current) {
      clearTimeout(burst.current.timer)
      burst.current.waiters.push(resolve)
    } else {
      burst.current = { timer: 0 as unknown as ReturnType<typeof setTimeout>, waiters: [resolve] }
    }
    const b = burst.current
    b.timer = setTimeout(() => {
      if (burst.current === b) burst.current = null
      void reload().finally(() => b.waiters.forEach(w => w()))
    }, 300)
  }), [reload])

  // Global refresh event — same signal as the TitleBar refresh button.
  useEffect(() => {
    const onRefresh = () => { void reloadCoalesced() }
    window.addEventListener('flux:refresh', onRefresh)
    return () => window.removeEventListener('flux:refresh', onRefresh)
  }, [reloadCoalesced])

  // Public setter that also triggers a debounced PUT (skips the initial load).
  const setState = useCallback((patch: (prev: ProductionState) => ProductionState) => {
    setStateRaw(prev => patch(prev))
  }, [])

  // Debounced persist. 400 ms mirrors Projects.tsx.
  const pending = useRef<{ timer: ReturnType<typeof setTimeout>; run: () => Promise<void> } | null>(null)
  useEffect(() => {
    if (!project || !loaded.current || state === fromServer.current) return
    const proj = project
    const snapshot = state
    const run = () => {
      pending.current = null
      return api.setProduction(proj, snapshot).then(r => {
        etagRef.current = undefined   // the PUT changed the server copy: our ETag is stale
        r.shots_assembled?.forEach(({ seq, shot, warnings }) =>
          warnings.forEach(w => toast.warning(`${seq}/${shot} : ${w}`)))
        if (r.locked_kept?.length) {
          toast.warning(tr(`Verrouillé, modification annulée : ${r.locked_kept.join(', ')}`, `Locked, change cancelled: ${r.locked_kept.join(', ')}`))
          void reload(true)
        }
      }).catch(() => { /* keep local edits; user sees them until next successful save */ })
    }
    const t = setTimeout(() => { void run() }, 400)
    pending.current = { timer: t, run }
    return () => { clearTimeout(t); if (pending.current?.timer === t) pending.current = null }
  }, [state, project]) // eslint-disable-line react-hooks/exhaustive-deps

  // A rename / delete on the server must not race a late debounced save (2026-10-01:
  // 1 -> 2 -> 100 in a row brought old names back): flush first, reload after.
  useEffect(() => {
    productionSync.flush = async () => {
      const p = pending.current
      if (!p) return
      clearTimeout(p.timer)
      await p.run()
    }
    productionSync.reload = reloadCoalesced
  }, [reloadCoalesced])

  const reloadNow = useCallback(() => reload(), [reload])

  return { state, setState, publishesByTask, publishesUnmatched, sequencesOnDisk, shotsOnDisk, loading, reload: reloadNow }
}
