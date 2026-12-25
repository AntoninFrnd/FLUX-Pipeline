// Where the open task shows in Production, a user preference kept on the machine: its row grows into it (the default),
// or a column on the right.
import { useCallback, useEffect, useState } from 'react'

export type TaskPanelPlace = 'row' | 'right'

const KEY = 'flux.ui.taskPanelPlace'
const EVENT = 'flux:task-panel-place-changed'

function read(): TaskPanelPlace {
  try { return localStorage.getItem(KEY) === 'right' ? 'right' : 'row' } catch { return 'row' }
}

export function useTaskPanelPlace(): [TaskPanelPlace, (place: TaskPanelPlace) => void] {
  const [place, setPlace] = useState(read)
  useEffect(() => {
    const sync = () => setPlace(read())
    window.addEventListener(EVENT, sync)
    return () => window.removeEventListener(EVENT, sync)
  }, [])
  const choose = useCallback((next: TaskPanelPlace) => {
    try { localStorage.setItem(KEY, next) } catch { /* blocked storage */ }
    setPlace(next)
    window.dispatchEvent(new Event(EVENT))
  }, [])
  return [place, choose]
}
