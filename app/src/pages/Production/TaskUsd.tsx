// TaskUsd: the USD of the shot or asset a task belongs to. Is it ready, what is waiting, import it,
// the layer of this task and the version of each task loaded.

import { useCallback, useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { toast } from 'sonner'
import { assembleShot, readAssembly, type Assembly } from '../../api/usdAssembly'
import { OpenInMenu, projectRelPath } from '../../components/shared/OpenInMenu'
import { useTr } from '../../i18n'
import type { EntityRef } from '../../lib/contracts'
import type { ProductionPublish } from '../../types'
import type { FavoriteOpenTarget } from './Production'
import { problemText, STATE_COLOR, stateWord } from '../usd/assemblyText'

const USD_FILE = /\.usd[ac]?$/i

export interface UsdState {
  assembly: Assembly | null
  error:    string
  assemble: () => Promise<void>
}

/** The assembled USD of *entity*, read again at each refresh; a sequence (null) has none. */
export function useUsd(entity: EntityRef | null): UsdState {
  const { tr } = useTr()
  const [assembly, setAssembly] = useState<Assembly | null>(null)
  const [error, setError] = useState('')
  const entityKey = JSON.stringify(entity)

  const read = useCallback(async (call: (entity: EntityRef) => Promise<Assembly>) => {
    const target = JSON.parse(entityKey) as EntityRef | null
    if (!target) return false
    try {
      setAssembly(await call(target))
      setError('')
      return true
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
      return false
    }
  }, [entityKey])

  useEffect(() => {
    const load = () => { void read(readAssembly) }
    load()
    window.addEventListener('flux:refresh', load)
    return () => window.removeEventListener('flux:refresh', load)
  }, [read])

  const assemble = async () => {
    if (await read(assembleShot)) toast.success(tr('Plan assemblé', 'Shot assembled'))
  }
  return { assembly, error, assemble }
}

/** In one word, is the USD of the shot or asset ready; empty while unknown. */
export function usdReadiness(assembly: Assembly | null, tr: (fr: string, en: string) => string): string {
  if (!assembly) return ''
  if (!assembly.files.length) return tr('pas encore créé', 'not created yet')
  return assembly.waiting.length ? tr('incomplet', 'incomplete') : tr('à jour', 'up to date')
}

export function TaskUsd({ entity, usd, publishes }: { entity: EntityRef; usd: UsdState; publishes: ProductionPublish[] }) {
  const { tr } = useTr()
  const navigate = useNavigate()
  const [busy, setBusy] = useState(false)
  const { assembly, error } = usd
  const isShot = entity.kind === 'entity:shot'
  const layer = publishes.find(publish => USD_FILE.test(publish.file))
  const loaded = (assembly?.lines ?? []).filter(line => line.version)

  const openAssembly = () => {
    const target: FavoriteOpenTarget = { project: entity.project, type: '', name: entity.name, step: 'ASSEMBLY' }
    navigate('/production', { state: { openFavorite: target } })
  }
  const assemble = async () => {
    setBusy(true)
    await usd.assemble()
    setBusy(false)
  }
  return (
    <div className="task-body">
      <div className="task-list">
        <h4>{isShot ? tr('USD du plan', 'Shot USD') : tr('USD de l’asset', 'Asset USD')}</h4>
        <p className="task-empty">{usdReadiness(assembly, tr)}</p>
        {error && <p className="task-warn">{error}</p>}
        <div className="task-actions">
          {!!assembly?.files.length && <OpenInMenu project={entity.project} relPath={projectRelPath(entity.project, assembly.files[0])} label={tr('Importer', 'Import')} />}
          {isShot
            ? <button type="button" className="task-btn" disabled={busy} onClick={() => void assemble()}>
                {busy ? tr('Assemblage…', 'Assembling…') : tr('Réassembler', 'Assemble again')}
              </button>
            : <button type="button" className="task-btn" onClick={openAssembly}>
                {tr('Ouvrir l’assemblage', 'Open the assembly')}
              </button>}
        </div>
        {assembly?.waiting.map(problem => <p key={`${problem.code}|${problem.where}`} className="task-warn">{problemText(tr, problem)}</p>)}
      </div>

      <div className="task-list">
        <h4>{tr('Cette tâche', 'This task')}</h4>
        <p className="task-empty" title={layer?.file}>{layer?.file ?? tr('Aucun publish USD', 'No USD publish')}</p>
        {layer && <div className="task-actions"><OpenInMenu project={entity.project} relPath={layer.path ?? ''} label={tr('Importer', 'Import')} /></div>}
      </div>

      <div className="task-list">
        <h4>{tr('Ce qui est chargé', 'What is loaded')}</h4>
        {loaded.length === 0 && <p className="task-empty">{tr('Rien pour l’instant', 'Nothing yet')}</p>}
        {loaded.map(line => (
          <div key={line.key} className="task-loaded" title={line.key}>
            <span>{[line.department, line.element].filter(Boolean).join(' · ')}</span>
            {line.state !== 'current' && <em style={{ color: STATE_COLOR[line.state] }}>{stateWord(tr, line.state)}</em>}
            <strong>{line.version}</strong>
          </div>
        ))}
      </div>
    </div>
  )
}
