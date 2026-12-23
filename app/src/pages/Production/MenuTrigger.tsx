// MenuTrigger - the button of a dropdown menu inside the Production page. The page is under a CSS zoom and its
// menus are mounted in body, outside it: placed from the raw position of the button, they drift and leave the
// window on the right. This button gives the menu its real place on screen; the rest is the Radix trigger.

import { forwardRef, useImperativeHandle, useRef, useState, type ComponentPropsWithoutRef } from 'react'
import * as Menu from '@radix-ui/react-dropdown-menu'
import { viewportRect, type HoverRect } from '../../components/shared/tooltipPosition'

/** What Radix reads on its trigger: where it is, and how to give it the focus back. */
interface TriggerHandle { getBoundingClientRect: () => HoverRect; contextElement: Element; focus: () => void }

const PlacedButton = forwardRef<TriggerHandle, ComponentPropsWithoutRef<'button'>>((props, ref) => {
  const button = useRef<HTMLButtonElement>(null)
  // One handle for the life of the button: Radix places the menu again, and renders, each time it gets a new one.
  const [handle] = useState<TriggerHandle>(() => ({
    getBoundingClientRect: () => viewportRect(button.current!),
    get contextElement() { return button.current! },
    focus: () => button.current?.focus(),
  }))
  useImperativeHandle(ref, () => handle)
  return <button type="button" {...props} ref={button} />
})

export function MenuTrigger(props: ComponentPropsWithoutRef<'button'>) {
  return <Menu.Trigger asChild><PlacedButton {...props} /></Menu.Trigger>
}
