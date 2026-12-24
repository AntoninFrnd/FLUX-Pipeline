// PublishRenderForm.tsx: images rendered by any Tractor job, sent by FLUX or not, become a version of a shot.

import { useState } from 'react'
import { toast } from 'sonner'
import { ChevronDown, ChevronRight, FolderOpen, Upload } from 'lucide-react'
import { api } from '../../api/client'
import type { RenderShot } from '../../api/client'
import { Select, SelectContent, SelectItem, SelectTrigger } from '../../components/shared/ui'
import { Row, btn, card, disabledIf, errMsg, hint, input, lbl, openDir, sel, useTr, warnText } from './renderUi'

type Published = Awaited<ReturnType<typeof api.renderPublish>>

export function PublishRenderForm({ project, shots }: { project: string; shots: RenderShot[] }) {
  const { tr } = useTr()
  const [open, setOpen] = useState(false)
  const [path, setPath] = useState('')
  const [shotKey, setShotKey] = useState('')
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [done, setDone] = useState<Published | null>(null)

  const browse = async () => {
    const picked = await window.electronAPI?.openFile?.([{ name: 'EXR', extensions: ['exr'] }])
    if (picked) setPath(picked)
  }

  const canPublish = !busy && !!path.trim() && !!shotKey
  const publish = async () => {
    if (!canPublish) return
    const [seq, shot] = shotKey.split('/')
    setBusy(true)
    try {
      const result = await api.renderPublish({ project, path: path.trim(), seq, shot, note })
      setDone(result)
      toast.success(tr(`${seq} ${shot} : ${result.version} publiée`, `${seq} ${shot}: ${result.version} published`))
    } catch (e) { toast.error(errMsg(e)) }
    finally { setBusy(false) }
  }

  const head = (
    <button type="button" onClick={() => setOpen(o => !o)}
      style={{ display: 'flex', alignItems: 'center', gap: 6, width: '100%', background: 'none', border: 'none', padding: 0, cursor: 'pointer', textAlign: 'left' }}>
      {open ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
      <span style={{ ...lbl, marginBottom: 0 }}>{tr('Publier un rendu fait avec Tractor', 'Publish a render made with Tractor')}</span>
    </button>
  )
  if (!open) return <div style={card}>{head}</div>

  return (
    <div style={{ ...card, display: 'flex', flexDirection: 'column', gap: 10 }}>
      {head}
      <Row label={tr('Images (une image, un motif #### ou le dossier)', 'Images (one image, a #### pattern or the folder)')}
        help={tr('Elles deviennent la prochaine version du plan, sous son nom. Les images de départ ne sont pas modifiées.',
          'They become the next version of the shot, under its name. The source images are not modified.')}>
        <div style={{ display: 'flex', gap: 6 }}>
          <input style={input} value={path} onChange={e => setPath(e.target.value)} />
          <button type="button" style={btn()} onClick={() => void browse()} title={tr('Parcourir', 'Browse')}><FolderOpen size={12} /></button>
        </div>
      </Row>
      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
        <Row label={tr('Plan', 'Shot')}>
          <Select value={shotKey} onValueChange={setShotKey}>
            <SelectTrigger style={sel}>{!shotKey && <span style={{ color: 'var(--ink-3)' }}>{tr('Choisir', 'Pick')}</span>}</SelectTrigger>
            <SelectContent>
              {shots.map(s => <SelectItem key={`${s.seq}/${s.shot}`} value={`${s.seq}/${s.shot}`}>{s.seq} / {s.shot}</SelectItem>)}
            </SelectContent>
          </Select>
        </Row>
        <Row label={tr('Note', 'Note')}>
          <input style={input} value={note} onChange={e => setNote(e.target.value)} />
        </Row>
      </div>
      <div>
        <button type="button" style={{ ...btn(true), ...disabledIf(!canPublish) }} onClick={() => void publish()}>
          <Upload size={11} strokeWidth={2} />{busy ? tr('Publication...', 'Publishing...') : tr('Publier', 'Publish')}
        </button>
      </div>
      {done && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
          <div style={{ ...hint, display: 'flex', alignItems: 'center', gap: 6 }}>
            {done.version} : {tr('images', 'images')} {done.frames[0]}-{done.frames[1]}
            <button type="button" style={btn()} onClick={() => openDir(done.output)}>{tr('Ouvrir le dossier', 'Open folder')}</button>
          </div>
          {done.warnings.map(w => <div key={w} style={warnText}>{w}</div>)}
        </div>
      )}
    </div>
  )
}
