// TimelinePreview — the panel under the Production Timeline (Tom retakes, after 09).
//
// Click on a shot: its preview (storyboard, animatic, anim ... or everything,
// see previewEdit.ts). Click on a sequence or "Montage": the auto edit of the
// sequence / of the whole edit, played here shot after shot (each shot keeps its
// duration; a shot without media is a gap). "Keyframe" sends the same edit to
// Keyframe Pro as one timeline (licensed API; otherwise the first video only).
// Each shot can pick its own department for the edit ("Plan", shared in the
// project); "Exporter" writes the edit as one H.264 .mov plus media + .otio/.edl.

import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { Clapperboard, Download, Film, Pause, Play, SkipBack, SkipForward, X } from 'lucide-react'
import { toast } from 'sonner'
import { api } from '../../api/client'
import { openInKeyframe } from '../../lib/keyframe'
import type { ProductionShot, ProductionState } from '../../types'
import type { Selection } from './Production'
import './tracking.css'
import {
  applyVersion, buildMontage, mediaGroups, pickMedia, previewCandidates, shotOrigin,
  type MontageClip, type PreviewMedia, type PreviewOrigin, type PreviewSource,
} from './previewEdit'
import { useTr } from '../../i18n'

const ORIGIN_LABELS: Array<{ id: PreviewOrigin; label: string }> = [
  { id: 'auto', label: 'Auto' }, { id: 'ref', label: 'Ref' }, { id: 'publish', label: 'Publish' },
]
// The source list comes from previewEdit.ts: only these two of its labels are French.
const SOURCE_LABEL_EN: Record<string, string> = { all: 'All', animatic: 'Animatic' }

// mov: H.264 playblasts play in Chromium; a codec it cannot decode (ProRes) ends in onError.
const PLAYABLE = ['mp4', 'mov', 'webm', 'ogv', 'ogg', 'm4v', 'png', 'jpg', 'jpeg', 'gif', 'webp', 'bmp', 'avif', 'svg']
const playable = (file: string) => PLAYABLE.includes(file.split('.').pop()?.toLowerCase() ?? '')

export function TimelinePreview({ project, state, selection, previews, loading, source, setSource, origin, setOrigin, rev, fps, framesOf, montage, setMontage, onPlayingShot, setShotSource, setShotPreview }: {
  project:   string
  state:     ProductionState
  selection: Selection
  previews:  Record<string, PreviewMedia[]>
  loading:   boolean
  source:    PreviewSource
  setSource: (s: PreviewSource) => void
  rev:       number                              // bumps when a /ref zone changes (cache buster)
  origin:    PreviewOrigin
  setOrigin: (o: PreviewOrigin) => void
  fps:      number
  framesOf:  (shot: ProductionShot) => number
  montage:   { seqId?: string } | null          // null = shot preview
  setMontage: (m: { seqId?: string } | null) => void
  onPlayingShot: (id: string | null) => void
  setShotSource: (shotId: string, group: string | null) => void   // per-shot department of the edit (shared)
  setShotPreview: (shotId: string, patch: { preview_origin?: PreviewOrigin; preview_version?: string }) => void   // per-shot origin / version (shared)
}) {
  const { tr } = useTr()
  const shot = selection.kind === 'shot' ? state.shots.find(s => s.id === selection.id) : undefined
  const seq = selection.kind === 'seq' ? state.sequences.find(s => s.id === selection.id) : undefined
  const shotSeq = shot ? state.sequences.find(s => s.id === shot.seq_id) : undefined

  // Source choices: only the stages that hold media, for the selected shot, else
  // for the whole edit (no Storyboard / Animatique entry when nothing is there).
  const sources = useMemo(() => {
    const groups = mediaGroups(state, shot ? [shot] : state.shots, previews)
    const out: Array<{ id: PreviewSource; label: string }> = [{ id: 'auto', label: 'Auto' }, { id: 'all', label: tr('Tout', 'All') }, ...groups]
    if (!out.some(o => o.id === source)) out.push({ id: source, label: tr(`${source} (vide)`, `${source} (empty)`) })
    return out
  }, [state, shot, previews, source])
  const groupsOf = (s: ProductionShot) => mediaGroups(state, [s], previews)
  // Versions offered for a shot: those of the media it shows (its source + origin), newest first.
  const versionsOf = (s: ProductionShot) => {
    const media = pickMedia(previews[s.id] ?? [], previewCandidates(state, s), s.preview_source || (source === 'all' ? 'auto' : source), shotOrigin(s, origin))[0]
    return media?.versions ?? []
  }
  const shotPickers = (s: ProductionShot) => (<>
    <ShotSourcePicker shot={s} groups={groupsOf(s)} onPick={g => setShotSource(s.id, g)} />
    <ShotOriginPicker shot={s} versions={versionsOf(s)} onPick={patch => setShotPreview(s.id, patch)} />
  </>)

  const clips = useMemo(
    () => (montage ? buildMontage(state, previews, source, fps, framesOf, montage.seqId, origin) : []),
    [montage, state, previews, source, origin, fps, framesOf],
  )

  const sendToKeyframe = (list: MontageClip[], title: string) => {
    const withMedia = list.filter(c => c.media)
    if (withMedia.length === 0) { void openInKeyframe(project, []); return }
    void openInKeyframe(project, withMedia.map(c => ({
      path: c.media!.abs_path, label: `${c.seq} ${c.shot} · ${c.media!.label} · ${c.media!.version || 'last'}`,
    })), { title, siblings: false, fallbackPath: withMedia[0].media!.abs_path })
  }
  // Montage open: its scope; else the selected sequence (or the shot's), else the film.
  const scope = () => {
    const seqId = montage ? montage.seqId : (seq?.id ?? shotSeq?.id)
    const list = buildMontage(state, previews, source, fps, framesOf, seqId, origin)
    const name = seqId ? state.sequences.find(s => s.id === seqId)?.name ?? tr('Montage', 'Edit') : tr(`${project} montage`, `${project} edit`)
    return { list, name }
  }
  const keyframeScope = () => { const { list, name } = scope(); sendToKeyframe(list, name) }

  const [exporting, setExporting] = useState(false)
  const exportScope = async () => {
    const { list, name } = scope()
    const dest = await window.electronAPI?.openFolder()
    if (!dest) return
    setExporting(true)
    const id = toast.loading(tr(`Export du montage ${name} (${list.length} plans)…`, `Exporting the edit ${name} (${list.length} shots)…`))
    try {
      const r = await api.exportMontage(project, {
        name, dest_dir: dest, fps, mov: true, folder: true,
        clips: list.map(c => ({ seq: c.seq, shot: c.shot, frames: c.frames,
          media: c.media ? { step: c.media.step, label: c.media.label, rel_path: c.media.rel_path, file: c.media.file, source: c.media.source } : null })),
      })
      toast.success(r.mov ? tr('Montage exporté (.mov + timeline)', 'Edit exported (.mov + timeline)') : tr('Montage exporté (timeline seulement)', 'Edit exported (timeline only)'), {
        id, description: r.dir, action: { label: tr('Ouvrir', 'Open'), onClick: () => void window.electronAPI?.openPath(r.dir) },
      })
      for (const w of r.warnings) toast.warning(w)
    } catch (e) {
      toast.error(tr(`Export impossible : ${e instanceof Error ? e.message : String(e)}`, `Export failed: ${e instanceof Error ? e.message : String(e)}`), { id })
    } finally { setExporting(false) }
  }

  return (
    <div className="timeline-preview">
      <div className="timeline-preview-head">
        <span className="timeline-preview-title">
          {montage ? tr(`Montage · ${montage.seqId ? state.sequences.find(s => s.id === montage.seqId)?.name ?? '' : tr('tout le film', 'the whole film')}`, `Edit · ${montage.seqId ? state.sequences.find(s => s.id === montage.seqId)?.name ?? '' : tr('tout le film', 'the whole film')}`)
            : shot ? `${shotSeq?.name ?? ''} ${shot.name}` : seq ? seq.name : tr('Aperçu', 'Preview')}
        </span>
        <label className="timeline-preview-source">
          <span>Source</span>
          <select value={source} onChange={e => setSource(e.target.value)} aria-label={tr('Source de l’aperçu', 'Preview source')}>
            {sources.map(o => <option key={o.id} value={o.id}>{tr(o.label, SOURCE_LABEL_EN[o.id] ?? o.label)}</option>)}
          </select>
        </label>
        <label className="timeline-preview-source" title={tr('Origine des médias : Auto (ref sinon publish), Ref (dépôt /ref), Publish (publiés)', 'Media origin: Auto (ref, else publish), Ref (/ref drop), Publish (published)')}>
          <span>{tr('Origine', 'Origin')}</span>
          <select value={origin} onChange={e => setOrigin(e.target.value as PreviewOrigin)} aria-label={tr('Origine de l’aperçu', 'Preview origin')}>
            {ORIGIN_LABELS.map(o => <option key={o.id} value={o.id}>{o.label}</option>)}
          </select>
        </label>
        <span style={{ flex: 1 }} />
        {montage
          ? <button className="timeline-preview-btn" onClick={() => setMontage(null)}><X size={11} /> {tr('Fermer le montage', 'Close the edit')}</button>
          : <button className="timeline-preview-btn" disabled={state.shots.length === 0}
              onClick={() => setMontage({ seqId: seq?.id ?? shotSeq?.id })}
              title={seq || shotSeq ? tr(`Lire les shots de ${(seq ?? shotSeq)!.name} à la suite`, `Play the shots of ${(seq ?? shotSeq)!.name} in a row`) : tr('Lire tous les shots à la suite', 'Play all the shots in a row')}>
              <Play size={11} /> {tr('Montage', 'Edit')}{seq || shotSeq ? ` ${(seq ?? shotSeq)!.name}` : ''}
            </button>}
        {!montage && (
          <button className="timeline-preview-btn" disabled={state.shots.length === 0} onClick={() => setMontage({})} title={tr('Lire tous les shots du film à la suite', 'Play all the shots of the film in a row')}>
            <Play size={11} /> {tr('Tout le film', 'Whole film')}
          </button>
        )}
        <button className="timeline-preview-btn" disabled={state.shots.length === 0} onClick={keyframeScope}
          title={tr('Ouvrir le montage dans Keyframe Pro (une timeline, shots dans l’ordre)', 'Open the edit in Keyframe Pro (one timeline, shots in order)')}>
          <Clapperboard size={11} /> Keyframe
        </button>
        <button className="timeline-preview-btn" disabled={state.shots.length === 0 || exporting} onClick={() => void exportScope()}
          title={tr('Exporter le montage : un .mov H.264 + les médias et une timeline .otio / .edl (Resolve, Premiere)', 'Export the edit: an H.264 .mov + the media and an .otio / .edl timeline (Resolve, Premiere)')}>
          <Download size={11} /> {exporting ? 'Export…' : tr('Exporter', 'Export')}
        </button>
      </div>

      {montage ? (
        <MontagePlayer project={project} rev={rev} clips={clips} loading={loading} onPlayingShot={onPlayingShot}
          shotPicker={c => {
            const s = state.shots.find(x => x.id === c.shotId)
            return s ? shotPickers(s) : null
          }} />
      ) : shot ? (<>
        <div className="timeline-preview-shotpick">
          {shotPickers(shot)}
        </div>
        <ShotPreview project={project} rev={rev} label={`${shotSeq?.name ?? ''} ${shot.name}`} loading={loading}
          media={pickMedia(previews[shot.id] ?? [], previewCandidates(state, shot), source, shotOrigin(shot, origin))
            .map(m => applyVersion(m, shot.preview_version))}
          empty={source === 'auto' || source === 'all' ? tr('Rien de publié en Production pour ce shot', 'Nothing published in Production for this shot')
            : tr(`Rien de publié en ${sources.find(o => o.id === source)?.label ?? source} pour ce shot`, `Nothing published in ${SOURCE_LABEL_EN[source] ?? sources.find(o => o.id === source)?.label ?? source} for this shot`)} />
      </>) : (
        <div className="timeline-preview-empty">{seq ? tr(`${seq.name} : lancez son montage ou choisissez un shot.`, `${seq.name}: start its edit or choose a shot.`) : tr('Choisissez un shot pour voir son aperçu.', 'Choose a shot to see its preview.')}</div>
      )}
    </div>
  )
}

// Department this shot uses in the edit, whatever the global source (shared in
// the project). Only the stages that hold media for the shot are offered.
function ShotSourcePicker({ shot, groups, onPick }: {
  shot: ProductionShot; groups: Array<{ id: string; label: string }>; onPick: (group: string | null) => void
}) {
  const { tr } = useTr()
  const value = shot.preview_source ?? ''
  const missing = !!value && !groups.some(g => g.id === value)
  return (
    <label className="timeline-preview-source" title={tr('Département utilisé pour ce plan dans le montage (partagé avec l\'équipe)', 'Department used for this shot in the edit (shared with the team)')}>
      <span>{tr('Plan', 'Shot')}</span>
      <select value={value} onChange={e => onPick(e.target.value || null)} aria-label={tr(`Département de ${shot.name} dans le montage`, `Department of ${shot.name} in the edit`)}>
        <option value="">{tr('Source globale', 'Global source')}</option>
        {groups.map(g => <option key={g.id} value={g.id}>{tr(g.label, SOURCE_LABEL_EN[g.id] ?? g.label)}</option>)}
        {missing && <option value={value}>{value} {tr('(vide, source globale)', '(empty, global source)')}</option>}
      </select>
    </label>
  )
}

// Origin and version this shot uses in the edit (shared in the project). Missing
// = inherit the global origin / LAST. A version absent from the list falls back to LAST.
function ShotOriginPicker({ shot, versions, onPick }: {
  shot: ProductionShot; versions: Array<{ version: string; file: string }>
  onPick: (patch: { preview_origin?: PreviewOrigin; preview_version?: string }) => void
}) {
  const { tr } = useTr()
  const origin = shot.preview_origin ?? ''
  const version = shot.preview_version ?? ''
  const missing = !!version && !versions.some(v => v.version === version)
  return (<>
    <label className="timeline-preview-source" title={tr('Origine des médias de ce plan (partagé avec l\'équipe)', 'Media origin of this shot (shared with the team)')}>
      <span>{tr('Origine', 'Origin')}</span>
      <select value={origin} onChange={e => onPick({ preview_origin: (e.target.value || undefined) as PreviewOrigin | undefined, preview_version: undefined })}
        aria-label={tr(`Origine de ${shot.name} dans le montage`, `Origin of ${shot.name} in the edit`)}>
        <option value="">{tr('Origine globale', 'Global origin')}</option>
        {ORIGIN_LABELS.map(o => <option key={o.id} value={o.id}>{o.label}</option>)}
      </select>
    </label>
    <label className="timeline-preview-source" title={tr('Version utilisée pour ce plan (last par défaut)', 'Version used for this shot (last by default)')}>
      <span>Version</span>
      <select value={version} onChange={e => onPick({ preview_version: e.target.value || undefined })}
        aria-label={tr(`Version de ${shot.name} dans le montage`, `Version of ${shot.name} in the edit`)}>
        <option value="">last</option>
        {versions.map(v => <option key={v.version} value={v.version}>{v.version}</option>)}
        {missing && <option value={version}>{version} {tr('(absente, last)', '(missing, last)')}</option>}
      </select>
    </label>
  </>)
}

function ShotPreview({ rev, project, label, media, loading, empty }: {
  rev: number; project: string; label: string; loading: boolean; empty: string
  media: Array<PreviewMedia & { group: string; label: string }>
}) {
  const { tr } = useTr()
  const [failed, setFailed] = useState<Set<string>>(new Set())
  if (media.length === 0) return <div className="timeline-preview-empty">{loading ? tr('Chargement…', 'Loading…') : empty}</div>
  return (
    <div className="timeline-preview-grid" data-count={media.length}>
      {media.map(m => (
        <figure key={m.step} className="timeline-preview-card">
          <div className="timeline-preview-media">
            {!playable(m.file) || failed.has(m.rel_path + m.file)
              ? <div className="timeline-preview-gap"><Film size={16} /> {tr('Format non lisible dans FLUX (Keyframe)', 'Format not readable in FLUX (Keyframe)')}</div>
              : m.kind === 'video'
                ? <video key={m.rel_path + m.version} src={api.refFileUrl(project, m.rel_path, m.file, m.source, rev)} controls muted playsInline preload="metadata"
                    onError={() => setFailed(f => new Set(f).add(m.rel_path + m.file))} />
                : <img src={api.refFileUrl(project, m.rel_path, m.file, m.source, rev)} alt={`${label} ${m.label}`} />}
          </div>
          <figcaption>
            <strong>{m.label}</strong>
            <span>{m.version || 'last'}{m.version_count > 1 ? ` · ${m.version_count} versions` : ''}</span>
            <span style={{ flex: 1 }} />
            {m.kind === 'video' && (
              <button className="timeline-preview-btn" title={tr('Ouvrir dans Keyframe Pro, avec les autres versions', 'Open in Keyframe Pro, with the other versions')}
                onClick={() => void openInKeyframe(project, [{ path: m.abs_path, label: `${label} · ${m.label} · ${m.version || 'last'}` }], { title: label, fallbackPath: m.abs_path })}>
                <Clapperboard size={10} /> Keyframe
              </button>
            )}
          </figcaption>
        </figure>
      ))}
    </div>
  )
}

// Shots one after the other. A video plays up to the shot duration (cut if longer);
// an image, a gap or an unreadable file holds for the shot duration.
function MontagePlayer({ rev, project, clips, loading, onPlayingShot, shotPicker }: {
  rev: number; project: string; clips: MontageClip[]; loading: boolean; onPlayingShot: (id: string | null) => void
  shotPicker: (clip: MontageClip) => ReactNode
}) {
  const { tr } = useTr()
  const [index, setIndex] = useState(0)
  const [playing, setPlaying] = useState(true)
  const videoRef = useRef<HTMLVideoElement | null>(null)
  const holdRef = useRef<number | undefined>(undefined)
  // Videos the browser could not decode: shown as unreadable, held like a gap.
  const [failed, setFailed] = useState<Set<string>>(new Set())
  const clip = clips[Math.min(index, clips.length - 1)]
  const isVideo = !!clip?.media && clip.media.kind === 'video' && playable(clip.media.file) && !failed.has(clip.shotId)
  const next = () => { if (index + 1 < clips.length) setIndex(index + 1); else setPlaying(false) }
  useEffect(() => () => window.clearTimeout(holdRef.current), [index])
  // A video shorter than its shot holds its last frame up to the shot duration (as the export).
  const onVideoEnded = (v: HTMLVideoElement) => {
    const rest = clip.seconds - v.currentTime
    if (rest > 0.05) holdRef.current = window.setTimeout(next, rest * 1000); else next()
  }

  useEffect(() => { onPlayingShot(clip?.shotId ?? null) }, [clip?.shotId])   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => () => onPlayingShot(null), [])                            // eslint-disable-line react-hooks/exhaustive-deps
  // Image, gap or unreadable: hold for the shot duration.
  useEffect(() => {
    if (!clip || isVideo || !playing) return
    const t = window.setTimeout(next, Math.max(200, clip.seconds * 1000))
    return () => window.clearTimeout(t)
  }, [clip, isVideo, playing])   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const v = videoRef.current
    if (!v) return
    if (playing) void v.play().catch(() => {}); else v.pause()
  }, [playing, index])

  if (clips.length === 0) return <div className="timeline-preview-empty">{loading ? tr('Chargement…', 'Loading…') : tr('Aucun shot dans ce montage', 'No shot in this edit')}</div>
  const total = clips.reduce((a, c) => a + c.frames, 0)
  const missing = clips.filter(c => !c.media).length
  return (
    <div className="timeline-montage">
      <div className="timeline-preview-media montage">
        {isVideo ? (
          <video ref={videoRef} key={clip.shotId} src={api.refFileUrl(project, clip.media!.rel_path, clip.media!.file, clip.media!.source, rev)}
            autoPlay={playing} muted playsInline
            onTimeUpdate={e => { if (e.currentTarget.currentTime >= clip.seconds) next() }}
            onEnded={e => onVideoEnded(e.currentTarget)} onError={() => setFailed(f => new Set(f).add(clip.shotId))} />
        ) : clip.media && playable(clip.media.file) ? (
          <img key={clip.shotId} src={api.refFileUrl(project, clip.media.rel_path, clip.media.file, clip.media.source, rev)} alt={clip.shot} />
        ) : (
          <div className="timeline-preview-gap">{clip.media ? tr('Format non lisible dans FLUX (Keyframe ou Exporter)', 'Format not readable in FLUX (Keyframe or Export)') : tr('Rien de publié', 'Nothing published')}</div>
        )}
      </div>
      <div className="timeline-montage-bar">
        <button className="timeline-preview-btn" aria-label={tr('Shot précédent', 'Previous shot')} onClick={() => setIndex(i => Math.max(0, i - 1))}><SkipBack size={11} /></button>
        <button className="timeline-preview-btn" aria-label={playing ? 'Pause' : tr('Lecture', 'Play')} onClick={() => { if (!playing && index >= clips.length - 1) setIndex(0); setPlaying(p => !p) }}>{playing ? <Pause size={11} /> : <Play size={11} />}</button>
        <button className="timeline-preview-btn" aria-label={tr('Shot suivant', 'Next shot')} onClick={() => setIndex(i => Math.min(clips.length - 1, i + 1))}><SkipForward size={11} /></button>
        <span className="timeline-montage-label">
          <strong>{clip.seq} {clip.shot}</strong> {clip.media ? `· ${clip.media.label} · ${clip.media.version || 'last'}` : ''} · {index + 1}/{clips.length}
        </span>
        {shotPicker(clip)}
        {missing > 0 && <span className="timeline-montage-missing">{missing} shot{missing > 1 ? 's' : ''} {tr('sans média', 'no media')}</span>}
      </div>
      {/* Edit strip: one segment per shot, width = duration. Click = jump there. */}
      <div className="timeline-montage-strip" role="list">
        {clips.map((c, i) => (
          <button key={c.shotId} role="listitem" title={`${c.seq} ${c.shot}${c.media ? ` · ${c.media.label}` : tr(' · rien de publié', ' · nothing published')}`}
            className={`${i === index ? 'current' : ''}${c.media ? '' : ' gap'}`}
            style={{ flexGrow: c.frames / Math.max(1, total) }}
            onClick={() => { setIndex(i); setPlaying(true) }} />
        ))}
      </div>
    </div>
  )
}
