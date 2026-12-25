// A column beside another one, with a thick bar between them that is dragged to choose which one gets the room.
// The bar is the same on every page. The width is remembered on this machine, one per column *id*.
import { useEffect, useRef, useState, type HTMLAttributes, type KeyboardEvent, type PointerEvent } from 'react'
import { useTr } from '../../i18n'

const KEYBOARD_STEP = 24

interface ResizableColumnProps extends HTMLAttributes<HTMLDivElement> {
  id: string
  /** Where the column stands: the bar is on its other side. */
  side: 'left' | 'right'
  /** Width before the first drag, in pixels or as a CSS width. */
  start: number | string
  min?: number
  /** Room always left to the rest of the line. */
  keep?: number
}

export function ResizableColumn({ id, side, start, min = 160, keep = 320, style, children, ...rest }: ResizableColumnProps) {
  const column = useRef<HTMLDivElement>(null)
  const drag = useRef<{ x: number; width: number } | null>(null)
  const [width, setWidth] = useState<number | null>(() => storedWidth(id))
  const { tr } = useTr()

  useEffect(() => storeWidth(id, width), [id, width])

  // The settings have a button that puts the interface back as it was.
  useEffect(() => {
    const reset = () => setWidth(null)
    window.addEventListener('flux:reset-ui', reset)
    return () => window.removeEventListener('flux:reset-ui', reset)
  }, [])

  const currentWidth = () => column.current?.offsetWidth ?? min

  const resize = (wanted: number) => {
    const room = column.current?.parentElement?.clientWidth ?? window.innerWidth
    setWidth(Math.round(Math.max(min, Math.min(wanted, room - keep))))
  }

  const startDrag = (event: PointerEvent<HTMLDivElement>) => {
    if (event.button !== 0) return
    event.currentTarget.setPointerCapture(event.pointerId)
    drag.current = { x: event.clientX, width: currentWidth() }
  }

  const followDrag = (event: PointerEvent<HTMLDivElement>) => {
    if (!drag.current) return
    const moved = event.clientX - drag.current.x
    resize(drag.current.width + (side === 'left' ? moved : -moved))
  }

  const endDrag = () => { drag.current = null }

  const resizeWithArrows = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return
    event.preventDefault()
    const towardsRight = event.key === 'ArrowRight'
    const grows = towardsRight === (side === 'left')
    resize(currentWidth() + (grows ? KEYBOARD_STEP : -KEYBOARD_STEP))
  }

  const bar = (
    <div className="column-bar" role="separator" aria-orientation="vertical" tabIndex={0}
      aria-label={tr('Largeur des colonnes', 'Column width')}
      title={tr('Glisser pour choisir la largeur, double clic pour la remettre', 'Drag to choose the width, double click to reset it')}
      onPointerDown={startDrag} onPointerMove={followDrag} onPointerUp={endDrag} onPointerCancel={endDrag}
      onDoubleClick={() => setWidth(null)} onKeyDown={resizeWithArrows} />
  )

  return <>
    {side === 'right' && bar}
    <div {...rest} ref={column}
      style={{ ...style, boxSizing: 'border-box', width: width ?? start, maxWidth: `calc(100% - ${keep}px)`, flexShrink: 0 }}>
      {children}
    </div>
    {side === 'left' && bar}
  </>
}

const storageKey = (id: string) => `flux.column.${id}`

function storedWidth(id: string): number | null {
  try {
    return Number(localStorage.getItem(storageKey(id))) || null
  } catch {
    return null
  }
}

function storeWidth(id: string, width: number | null): void {
  try {
    if (width === null) localStorage.removeItem(storageKey(id))
    else localStorage.setItem(storageKey(id), String(width))
  } catch { /* storage blocked: the width lasts as long as the page */ }
}
