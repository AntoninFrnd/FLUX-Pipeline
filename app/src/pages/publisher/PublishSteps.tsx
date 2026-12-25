// What to do inside each software before publishing, said where the artist publishes. Open the first time, then as they left it.

import { useState } from 'react'
import { ChevronDown, ChevronRight } from 'lucide-react'
import { useTr } from '../../i18n'

type Text = readonly [fr: string, en: string]

const STORED = 'flux.publisher.steps'

const STEPS: Record<string, readonly Text[]> = {
  Maya: [
    ['Sélectionne dans Maya ce que tu publies (la scène entière si tu publies un .ma ou un .mb).',
     'Select in Maya what you publish (the whole scene for a .ma or a .mb).'],
    ['Choisis ici la tâche et le format, puis publie.', 'Pick the task and the format here, then publish.'],
  ],
  Houdini: [
    ["Sélectionne le node à publier : SOP, objet, caméra, LOP, COP ou ROP. S'il y en a plusieurs, le premier compte.",
     'Select the node to publish: SOP, object, camera, LOP, COP or ROP. With several, the first one counts.'],
    ["En USD, pose un Layer Break après ton import : seul ce qui est en dessous est publié.",
     'In USD, put a Layer Break after your import: only what is below it is published.'],
    ['Ou branche ton node dans un FLUX Export et clique « Publier dans FLUX » dessus.',
     'Or plug your node into a FLUX Export and click its "Publier dans FLUX" button.'],
  ],
  Mari: [
    ["Choisis l'objet que tu peins : sans autre réglage, FLUX publie ses channels.",
     'Pick the object you paint: with nothing else set, FLUX publishes its channels.'],
    ["Pour publier un node précis : sélectionne-le (un Bake Point par exemple), puis menu FLUX > FLUX Export.",
     'To publish a precise node: select it (a Bake Point for example), then menu FLUX > FLUX Export.'],
    ["Sur le node FLUX Export, choisis la map dans « Map FLUX ». Dès qu'il y en a un, seuls ces nodes sont publiés.",
     'On the FLUX Export node, pick the map in "Map FLUX". As soon as there is one, only these nodes are published.'],
  ],
  ZBrush: [
    ['Choisis ton tool, puis clique « Export FLUX » dans le menu FLUX de ZBrush.',
     'Pick your tool, then click "Export FLUX" in the FLUX menu of ZBrush.'],
    ["ZBrush attend FLUX : publie d'ici, il se libère ensuite.", 'ZBrush waits for FLUX: publish from here, it is released after.'],
  ],
  Blender: [
    ['Rien à sélectionner : toute la scène est publiée. Pour un seul objet, sélectionne-le et choisis « Sélection » ici.',
     'Nothing to select: the whole scene is published. For one object, select it and pick "Selection" here.'],
    ['Pour une animation, active « Animation » ici et donne les frames.', 'For an animation, turn on "Animation" here and give the frames.'],
  ],
  Nuke: [
    ["Sélectionne le node à sortir : FLUX crée le Write, rend et l'enlève.",
     'Select the node to output: FLUX makes the Write, renders and removes it.'],
    ["Pour un .nk, rien à sélectionner : tout le script est publié.", 'For a .nk, nothing to select: the whole script is published.'],
  ],
  Photoshop: [
    ["Mets au premier plan le document à publier. Il reste ouvert, tel quel.", 'Bring the document to publish to the front. It stays open, as it is.'],
  ],
  Painter: [
    ["Ouvre ton projet dans Painter, puis coche ici les texture sets et les maps à sortir.",
     'Open your project in Painter, then tick here the texture sets and the maps to output.'],
  ],
  Designer: [
    ['Ouvre ton package dans Designer, puis choisis ici le graph à sortir.', 'Open your package in Designer, then pick here the graph to output.'],
  ],
  Marvelous: [
    ['Ouvre ton vêtement, bridge FLUX lancé : tout le vêtement est publié.', 'Open your garment with the FLUX bridge started: the whole garment is published.'],
  ],
}

function storedOpen(): boolean {
  try {
    return localStorage.getItem(STORED) !== 'closed'
  } catch {
    return true
  }
}

export function PublishSteps({ software }: { software: string }) {
  const { tr } = useTr()
  const [open, setOpen] = useState(storedOpen)
  const steps = STEPS[software]
  if (!steps) return null

  const toggle = () => {
    setOpen(!open)
    try { localStorage.setItem(STORED, open ? 'closed' : 'open') } catch { /* storage blocked */ }
  }

  const Arrow = open ? ChevronDown : ChevronRight
  return (
    <div style={{ fontSize: 11.5, color: 'var(--ink-3)', lineHeight: 1.5 }}>
      <button type="button" onClick={toggle} aria-expanded={open}
        style={{ display: 'flex', alignItems: 'center', gap: 4, padding: 0, border: 0, background: 'none', color: 'var(--ink-2)', font: 'inherit', cursor: 'pointer' }}>
        <Arrow size={13} />
        {tr(`Comment publier depuis ${software}`, `How to publish from ${software}`)}
      </button>
      {open && (
        <ol style={{ margin: '4px 0 0', paddingLeft: 32, listStyle: 'decimal' }}>
          {steps.map(([fr, en]) => <li key={en}>{tr(fr, en)}</li>)}
        </ol>
      )}
    </div>
  )
}
