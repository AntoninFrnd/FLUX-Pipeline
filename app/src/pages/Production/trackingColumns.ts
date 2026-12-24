// trackingColumns.ts - which columns the production table shows: the departments first, the others when there is room.

export const IDENTITY_WIDTH = 190
export const TIMING_WIDTH = 86
export const CASTING_WIDTH = 120
const DEPARTMENT_WIDTH = 78
const DEPARTMENT_MIN_WIDTH = 58

export interface TableColumns {
  timing: boolean
  casting: boolean
  minWidth: number   // under it the table scrolls sideways, the last resort
}

/** *room*: width of the table on screen, null before it is measured. */
export function tableColumns(room: number | null, departments: number, timed: boolean): TableColumns {
  const spare = room === null ? Infinity : room - IDENTITY_WIDTH - departments * DEPARTMENT_WIDTH
  const timing = timed && spare >= TIMING_WIDTH
  const casting = spare >= CASTING_WIDTH + (timed ? TIMING_WIDTH : 0)
  const others = (timing ? TIMING_WIDTH : 0) + (casting ? CASTING_WIDTH : 0)
  return { timing, casting, minWidth: IDENTITY_WIDTH + others + departments * DEPARTMENT_MIN_WIDTH }
}
