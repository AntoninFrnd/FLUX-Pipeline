// useContracts.ts - React hooks over the contract routes (api/contracts.ts), provider agnostic.
//
// No front cache on purpose: the pipe may be written outside FLUX (Kitsu web, studio
// scripts), the Kitsu provider already caches with a TTL (PRODUCT_GOAL §3). Each hook
// re-reads when its arguments change, on 'flux:refresh', and on reload().
// A null argument means "nothing to load yet" (data null, not loading).

import { useCallback, useEffect, useRef, useState } from 'react'
import { contracts } from '../api/contracts'
import { refId, type Entity, type EntityKind, type EntityRef, type LiveState, type Task, type TraitsQuery, type Version } from '../lib/contracts'

export interface ContractError { message: string; status: number | null }

export interface ContractQuery<T> {
  data: T | null
  loading: boolean
  error: ContractError | null
  reload: () => void
}

function toError(e: unknown): ContractError {
  const err = e as { message?: string; status?: number }
  return { message: err?.message || String(e), status: typeof err?.status === 'number' ? err.status : null }
}

/** Run *load* whenever *key* changes (null key = idle). Late answers of an old key are dropped. */
export function useContractQuery<T>(key: string | null, load: () => Promise<T>): ContractQuery<T> {
  const [state, setState] = useState<{ data: T | null; loading: boolean; error: ContractError | null }>(
    { data: null, loading: key !== null, error: null })
  const [tick, setTick] = useState(0)
  const loadRef = useRef(load)
  loadRef.current = load

  useEffect(() => {
    if (key === null) { setState({ data: null, loading: false, error: null }); return }
    let alive = true
    setState(s => ({ ...s, loading: true, error: null }))
    loadRef.current()
      .then(data => { if (alive) setState({ data, loading: false, error: null }) })
      .catch(e => { if (alive) setState({ data: null, loading: false, error: toError(e) }) })
    return () => { alive = false }
  }, [key, tick])

  useEffect(() => {
    const onRefresh = () => setTick(t => t + 1)
    window.addEventListener('flux:refresh', onRefresh)
    return () => window.removeEventListener('flux:refresh', onRefresh)
  }, [])

  const reload = useCallback(() => setTick(t => t + 1), [])
  return { ...state, reload }
}

/** Entities of *project* (null = idle), by kind and ancestor chain. */
export function useEntities(project: string | null, kind?: EntityKind, parent?: string): ContractQuery<Entity[]> {
  const key = project === null ? null : `entities|${project}|${kind ?? ''}|${parent ?? ''}`
  return useContractQuery(key, () => contracts.listEntities(project as string, kind, parent).then(r => r.entities))
}

/** Tasks of *ref* (null = idle). */
export function useTasks(ref: EntityRef | null): ContractQuery<Task[]> {
  const key = ref === null ? null : `tasks|${ref.project}|${refId(ref)}`
  return useContractQuery(key, () => contracts.listTasks(ref as EntityRef).then(r => r.tasks))
}

/** Published versions of *ref* for *traits* (null = idle), oldest first. */
export function useVersions(ref: EntityRef | null, traits: TraitsQuery | null): ContractQuery<Version[]> {
  const key = ref === null || traits === null ? null
    : `versions|${ref.project}|${refId(ref)}|${traits.step}|${traits.task ?? ''}|${traits.variant ?? ''}|${traits.format ?? ''}`
  return useContractQuery(key, () => contracts.listVersions(ref as EntityRef, traits as TraitsQuery).then(r => r.versions))
}

/** Live version of *ref* for *traits*. */
export function useLive(ref: EntityRef, traits: TraitsQuery): ContractQuery<LiveState> {
  const key = `live|${ref.project}|${refId(ref)}|${traits.step}|${traits.task ?? ''}|${traits.variant ?? ''}`
  return useContractQuery(key, () => contracts.getLive(ref, traits))
}
