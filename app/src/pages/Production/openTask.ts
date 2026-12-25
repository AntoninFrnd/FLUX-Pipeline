// openTask: the task open in the panel, given to the table on screen, which draws the panel under the task's row.

import { createContext } from 'react'

export interface OpenTask {
  entityId: string
  taskName: string
  subtask:  string          // '' = the task itself
  panel:    React.ReactNode // null when it shows outside the table
  close:    () => void
}

export const OpenTaskContext = createContext<OpenTask | null>(null)
