// UsdLibrary.tsx — the USD page content: everything already published in the project.
// Left: assets (assembled by FLUX at each publish) and decors (assemblies), with search,
// sort and filter by classification tokens (retake 03, lib/usdTokenSort).
// Right: one entity in four views, like a documented USD pipeline tool (AYON scene
// inventory / Solaris stage manager): Content (departments, or instances, editable),
// Versions (decors), Composition (what the file really gives) and Dependencies.
// Backend: GET /usd/library, /usd/composition, POST /usd/assembly/{create,edit,layout/publish}.

import { useCallback, useEffect, useMemo, useState } from 'react'
import { Box, Boxes, RefreshCw, Copy, AlertTriangle, Search, Pencil, Check, X, Trash2, FolderOpen, ClipboardList, Plus, CopyPlus, Upload } from 'lucide-react'
import { useLocation, useNavigate } from 'react-router-dom'
import { toast } from 'sonner'
import { Btn, SecTitle, Pill } from '../../components/shared/ui'
import { api } from '../../api/client'
import type {
  UsdAssemblyInfo, UsdAssemblyOp, UsdComponentInfo, UsdComposition, UsdLibrary as Library, UsdPrimNode,
} from '../../api/client'
import { useI18n, trNow } from '../../i18n'
import { OpenInMenu, projectRelPath } from '../../components/shared/OpenInMenu'
import { ExpandPicker } from '../../components/shared/ExpandPicker'
import { useSessionState } from '../../hooks/useSessionState'
import { NO_TOKEN, SORT_NAME, sortAndFilter, tokenValue, tokenValues } from '../../lib/usdTokenSort'

type Tab = 'components' | 'assemblies'
type DetailTab = 'content' | 'versions' | 'composition' | 'deps'
type Selection = { tab: Tab; name: string } | null

const stateColor: Record<UsdComponentInfo['state'], string> = {
  ok: 'var(--ok)', waiting: 'var(--warn)',
}

const mono: React.CSSProperties = { fontFamily: 'var(--mono)', fontSize: 11.5 }

export function UsdLibrary({ project, projects, onProject }: {
  project: string | null | undefined; projects: string[]; onProject: (name: string) => void
}) {
  const { t: tr } = useI18n()
  const [lib, setLib] = useState<Library | null>(null)
  const [loading, setLoading] = useState(false)
  const [tab, setTab] = useState<Tab>('components')
  const [query, setQuery] = useState('')
  // Sort key and token filter survive page changes for the session (like the Publisher).
  const [sortKey, setSortKey] = useSessionState<string>('usd.lib.sort', SORT_NAME)
  const [tokenFilter, setTokenFilter] = useSessionState<Record<string, string[]>>('usd.lib.tokenFilter', {})
  const [sel, setSel] = useState<Selection>(null)

  const load = useCallback(() => {
    if (!project) { setLib(null); return }
    setLoading(true)
    api.getUsdLibrary(project)
      .then(setLib)
      .catch(e => { setLib(null); toast.error(e instanceof Error ? e.message : String(e)) })
      .finally(() => setLoading(false))
  }, [project])

  useEffect(() => { load() }, [load])

  const q = query.trim().toLowerCase()
  const tokenKeys = lib?.token_keys ?? []
  // A sort key gone from the project (token category removed) falls back to the name.
  const activeSort = sortKey === SORT_NAME || tokenKeys.includes(sortKey) ? sortKey : SORT_NAME
  const selected = useMemo(() => activeSort === SORT_NAME ? [] : (tokenFilter[activeSort] ?? []), [activeSort, tokenFilter])
  const components = useMemo(
    () => sortAndFilter((lib?.components ?? []).filter(c => !q || c.name.toLowerCase().includes(q)), activeSort, selected),
    [lib, q, activeSort, selected])
  const assemblies = useMemo(
    () => sortAndFilter((lib?.assemblies ?? []).filter(a => !q || a.name.toLowerCase().includes(q)), activeSort, selected),
    [lib, q, activeSort, selected])
  // Values offered as filter chips: those of the current tab, plus selected ones that
  // no longer exist (shown as obsolete so the artist can drop them).
  const tabEntries = tab === 'components' ? (lib?.components ?? []) : (lib?.assemblies ?? [])
  const presentValues = activeSort === SORT_NAME ? [] : tokenValues(tabEntries, activeSort)
  const obsoleteValues = lib ? selected.filter(v => !presentValues.includes(v)) : []
  function toggleValue(v: string) {
    setTokenFilter(f => {
      const cur = f[activeSort] ?? []
      return { ...f, [activeSort]: cur.includes(v) ? cur.filter(x => x !== v) : [...cur, v] }
    })
  }
  const groupLabel = (v: string) => v === NO_TOKEN ? tr('usd.lib.noToken') : v

  const selComponent = sel?.tab === 'components' ? lib?.components.find(c => c.name === sel.name) : undefined
  const selAssembly = sel?.tab === 'assemblies' ? lib?.assemblies.find(a => a.name === sel.name) : undefined

  useEffect(() => { setSel(null) }, [project])

  // Deep link (Production "USD assemble" task -> Ouvrir la page USD): select that
  // asset's component, or its assembly for a decor, once the library is loaded.
  const location = useLocation()
  const [pendingOpen, setPendingOpen] = useState<string | null>(null)
  useEffect(() => {
    const name = (location.state as { openUsd?: string } | null)?.openUsd
    if (name) {
      setPendingOpen(name)
      window.history.replaceState({}, '')
    }
  }, [location.state])
  useEffect(() => {
    if (!pendingOpen || !lib) return
    if (lib.components.some(c => c.name === pendingOpen)) goTo('components', pendingOpen)
    else if (lib.assemblies.some(a => a.name === pendingOpen)) goTo('assemblies', pendingOpen)
    else toast.info(trNow(`${pendingOpen} : rien d'assemblé, publie un département en USD`, `${pendingOpen}: nothing assembled yet, publish a department as USD`))
    setPendingOpen(null)
  }, [pendingOpen, lib])   // eslint-disable-line react-hooks/exhaustive-deps

  // Changing section drops the previous selection: the right panel waits for a new pick.
  function switchTab(tabName: Tab) {
    if (tabName === tab) return
    setTab(tabName)
    setSel(null)
  }

  function goTo(tabName: Tab, name: string) {
    setTab(tabName)
    setQuery('')
    setSel({ tab: tabName, name })
  }

  const projectPicker = (
    <select value={project ?? ''} onChange={e => onProject(e.target.value)} title={tr('usd.project')}
      style={{ ...selectStyle, width: '100%', height: 26 }}>
      {!project && <option value="">{tr('usd.lib.noProject')}</option>}
      {projects.map(p => <option key={p} value={p}>{p}</option>)}
    </select>
  )

  if (!project) {
    return <div style={{ padding: 20, width: 320, display: 'flex', flexDirection: 'column', gap: 8 }}>{projectPicker}</div>
  }

  return (
    <div style={{ flex: 1, display: 'flex', minHeight: 0, overflow: 'hidden' }}>
      {/* ── left: list ─────────────────────────────────────────────────────── */}
      <div style={{ width: 320, flexShrink: 0, borderRight: '1px solid var(--rule)', display: 'flex', flexDirection: 'column', minHeight: 0 }}>
        <div style={{ padding: '12px 14px 8px', display: 'flex', flexDirection: 'column', gap: 8 }}>
          {projectPicker}
          <div style={{ display: 'flex', gap: 4, alignItems: 'center' }}>
            <Pill active={tab === 'components'} onClick={() => switchTab('components')} style={{ cursor: 'pointer' }}>
              {tr('usd.lib.components')} {lib ? lib.components.length : ''}
            </Pill>
            <Pill active={tab === 'assemblies'} onClick={() => switchTab('assemblies')} style={{ cursor: 'pointer' }}>
              {tr('usd.lib.assemblies')} {lib ? lib.assemblies.length : ''}
            </Pill>
            <div style={{ flex: 1 }} />
            <Btn sm ghost title={tr('usd.lib.refresh')} onClick={load}>
              <RefreshCw size={11} strokeWidth={2} style={loading ? { animation: 'spin 1s linear infinite' } : undefined} />
            </Btn>
          </div>
          <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
            <div style={{ position: 'relative', flex: 1, minWidth: 0 }}>
            <Search size={11} strokeWidth={2} color="var(--ink-4)" style={{ position: 'absolute', left: 8, top: 8 }} />
            <input
              value={query}
              onChange={e => setQuery(e.target.value)}
              placeholder={tr('usd.lib.search')}
              style={{
                width: '100%', height: 26, padding: '0 8px 0 24px', borderRadius: 5, border: '1px solid var(--rule-2)',
                background: 'var(--bg-deep)', color: 'var(--ink)', fontSize: 11, outline: 'none', boxSizing: 'border-box',
              }}
            />
            </div>
            {tokenKeys.length > 0 && (
              <ExpandPicker title={tr('usd.lib.sortBy')} mono value={activeSort} onChange={setSortKey}
                options={[{ value: SORT_NAME, label: tr('usd.lib.sortName') },
                  ...tokenKeys.map(k => ({ value: k, label: k, title: `${tr('usd.lib.sortBy')} ${k}` }))]} />
            )}
          </div>
          {activeSort !== SORT_NAME && (presentValues.length > 1 || selected.length > 0) && (
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4, alignItems: 'center' }}>
              {presentValues.map(v => (
                <Pill key={v} active={selected.includes(v)} onClick={() => toggleValue(v)}
                  style={{ cursor: 'pointer', fontFamily: v === NO_TOKEN ? undefined : 'var(--mono)' }}>
                  {groupLabel(v)} {tabEntries.filter(e => tokenValue(e, activeSort) === v).length}
                </Pill>
              ))}
              {obsoleteValues.map(v => (
                <span key={v} title={tr('usd.lib.obsoleteToken')} onClick={() => toggleValue(v)}
                  style={{ ...mono, cursor: 'pointer', color: 'var(--warn)', textDecoration: 'line-through', padding: '0 4px' }}>
                  {groupLabel(v)} <X size={9} strokeWidth={2} />
                </span>
              ))}
              {selected.length > 0 && (
                <Btn sm ghost onClick={() => setTokenFilter(f => ({ ...f, [activeSort]: [] }))}>{tr('usd.lib.clearFilter')}</Btn>
              )}
            </div>
          )}
        </div>

        {tab === 'assemblies' && lib && (
          <NewAssembly project={project} assemblies={lib.assemblies}
            onCreated={name => { load(); goTo('assemblies', name) }} />
        )}
        <div style={{ flex: 1, overflowY: 'auto', padding: '0 8px 12px', display: 'flex', flexDirection: 'column', gap: 2 }}>
          {tab === 'components' && components.map((c, i) => (
            <div key={c.name} style={{ display: 'contents' }}>
            {activeSort !== SORT_NAME && (i === 0 || tokenValue(components[i - 1], activeSort) !== tokenValue(c, activeSort)) && (
              <GroupHeader label={groupLabel(tokenValue(c, activeSort))} />
            )}
            <ListRow active={sel?.tab === 'components' && sel.name === c.name}
              onClick={() => setSel({ tab: 'components', name: c.name })}
              icon={<Box size={12} strokeWidth={1.75} />}
              title={c.name}
              meta={<>
                <span style={{ width: 6, height: 6, borderRadius: 3, background: stateColor[c.state], flexShrink: 0 }} />
              </>}
              sub={`${c.departments.map(d => d.department).join(' · ') || '-'}${c.used_by.length ? `  ·  ${c.used_by.length} asm` : ''}`}
            />
            </div>
          ))}
          {tab === 'assemblies' && assemblies.map((a, i) => (
            <div key={a.file} style={{ display: 'contents' }}>
            {activeSort !== SORT_NAME && (i === 0 || tokenValue(assemblies[i - 1], activeSort) !== tokenValue(a, activeSort)) && (
              <GroupHeader label={groupLabel(tokenValue(a, activeSort))} />
            )}
            <ListRow active={sel?.tab === 'assemblies' && sel.name === a.name}
              onClick={() => setSel({ tab: 'assemblies', name: a.name })}
              icon={<Boxes size={12} strokeWidth={1.75} />}
              title={a.name}
              meta={<>
                <span style={{ ...mono, color: 'var(--ink-3)' }}>{a.version ?? '-'}</span>
                {a.broken > 0 && <AlertTriangle size={11} strokeWidth={2} color="var(--err)" />}
              </>}
              sub={`${a.instances.length} ${tr('usd.lib.instances').toLowerCase()}`}
            />
            </div>
          ))}
          {lib &&(tab === 'components' ? components : assemblies).length === 0 && (
            <div className="lbl" style={{ padding: '8px 6px', fontSize: 11, color: 'var(--ink-4)', lineHeight: 1.5 }}>
              {tr('usd.lib.empty')}
              {tab === 'components' && <><br />{tr('usd.lib.emptyAssets')}</>}
            </div>
          )}
        </div>
      </div>

      {/* ── right: detail ──────────────────────────────────────────────────── */}
      <div style={{ flex: 1, minWidth: 0, overflowY: 'auto', padding: '14px 20px 20px' }}>
        {selComponent ? (
          <ComponentDetail project={project} comp={selComponent} onOpenAssembly={n => goTo('assemblies', n)} />
        ) : selAssembly ? (
          <AssemblyDetail project={project} asm={selAssembly} components={lib?.components ?? []}
            onOpenComponent={n => goTo('components', n)} onChanged={load} />
        ) : (
          <div className="lbl" style={{ fontSize: 11, color: 'var(--ink-4)' }}>{tr('usd.lib.pick')}</div>
        )}
      </div>
    </div>
  )
}

function GroupHeader({ label }: { label: string }) {
  return (
    <div className="lbl" style={{ ...mono, fontSize: 11, color: 'var(--ink-4)', padding: '8px 6px 2px', letterSpacing: '.04em' }}>
      {label}
    </div>
  )
}

function ListRow({ active, onClick, icon, title, meta, sub }: {
  active: boolean; onClick: () => void; icon: React.ReactNode; title: string; meta: React.ReactNode; sub: string
}) {
  return (
    <div onClick={onClick} className="row" style={{
      padding: '6px 8px', borderRadius: 5, cursor: 'pointer',
      background: active ? 'var(--accent-soft)' : undefined,
      display: 'flex', flexDirection: 'column', gap: 2,
    }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 6, color: active ? 'var(--accent-hi)' : 'var(--ink-3)' }}>
        {icon}
        <span style={{ fontSize: 11.5, fontWeight: 500, color: active ? 'var(--accent-hi)' : 'var(--ink)', flex: 1, minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{title}</span>
        {meta}
      </div>
      <span className="lbl" style={{ fontSize: 11, color: 'var(--ink-4)', paddingLeft: 18 }}>{sub}</span>
    </div>
  )
}

function copy(text: string, okMsg: string) {
  navigator.clipboard.writeText(text).then(() => toast.success(okMsg)).catch(() => toast.error(text))
}

const selectStyle: React.CSSProperties = {
  height: 24, padding: '0 6px', borderRadius: 5, border: '1px solid var(--rule-2)',
  background: 'var(--bg-deep)', color: 'var(--ink)', fontSize: 11, outline: 'none', cursor: 'pointer',
}

function errMsg(e: unknown): string {
  return e instanceof Error ? e.message : String(e)
}

// ── component: what FLUX assembled for the asset ─────────────────────────────

// Yellow panel : informs only.
function WarningPanel({ warnings }: { warnings: string[] }) {
  if (warnings.length === 0) return null
  return (
    <div style={{
      padding: '8px 10px', borderRadius: 6, border: '1px solid var(--warn)',
      background: 'color-mix(in oklch, var(--warn) 10%, var(--paper-2))',
      display: 'flex', flexDirection: 'column', gap: 3,
    }}>
      {warnings.map(w => (
        <span key={w} style={{ fontSize: 11, color: 'var(--warn)', display: 'flex', gap: 6, alignItems: 'flex-start', lineHeight: 1.45 }}>
          <AlertTriangle size={11} strokeWidth={2} style={{ flexShrink: 0, marginTop: 2 }} /> {w}
        </span>
      ))}
    </div>
  )
}

function ComponentDetail({ project, comp, onOpenAssembly }: {
  project: string; comp: UsdComponentInfo; onOpenAssembly: (name: string) => void
}) {
  const { t: tr } = useI18n()
  const navigate = useNavigate()
  const [tab, setTab] = useState<DetailTab>('content')
  const assetDir = comp.dir.replace(/[\\/]usd[\\/].*$/i, '')

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 6, maxWidth: 820 }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
        <Box size={15} strokeWidth={1.75} color="var(--ink-3)" />
        <span style={{ fontSize: 14, fontWeight: 600, color: 'var(--ink)' }}>{comp.name}</span>
        <span className="lbl" style={{ fontSize: 11, color: stateColor[comp.state] }}>{tr(`usd.lib.state.${comp.state}`)}</span>
        <div style={{ flex: 1 }} />
        <Btn sm ghost onClick={() => navigate('/projects', { state: { openPath: assetDir } })} title={assetDir}>
          <FolderOpen size={11} strokeWidth={2} /> {tr('usd.lib.openFolder')}
        </Btn>
        {comp.type && (
          <Btn sm ghost onClick={() => navigate('/production', {
            // The asset's "USD assemble" panel (2026-09-26), not its first step.
            state: { openFavorite: { project, type: comp.type ?? '', name: comp.name, step: 'USD' } },
          })}>
            <ClipboardList size={11} strokeWidth={2} /> {tr('usd.lib.openProduction')}
          </Btn>
        )}
        <OpenInMenu project={project} relPath={projectRelPath(project, comp.live)} />
        <Btn sm ghost onClick={() => copy(comp.live, tr('usd.lib.copied'))} title={comp.live}>
          <Copy size={11} strokeWidth={2} />
        </Btn>
      </div>

      <DetailTabs tabs={['content', 'composition', 'deps']} tab={tab} onTab={setTab} />

      {tab === 'content' && (<>
        <WarningPanel warnings={comp.waiting} />
        <div className="card" style={{ padding: '6px 10px', display: 'flex', flexDirection: 'column', gap: 3 }}>
          {comp.departments.map(d => (
            <div key={d.department} style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <span style={{ fontSize: 11, color: 'var(--ink-2)', flex: 1 }}>{d.department}</span>
              <span style={{ ...mono, color: 'var(--ink-3)' }}>{d.version}</span>
            </div>
          ))}
          {comp.departments.length === 0 && <span className="lbl" style={{ fontSize: 11, color: 'var(--ink-4)' }}>-</span>}
        </div>
      </>)}

      {tab === 'composition' && <CompositionView project={project} file={comp.live} />}

      {tab === 'deps' && (<>
        <SecTitle>{tr('usd.lib.usedBy')}</SecTitle>
        <div style={{ display: 'flex', gap: 4, flexWrap: 'wrap' }}>
          {comp.used_by.length === 0 && <span className="lbl" style={{ fontSize: 11, color: 'var(--ink-4)' }}>{tr('usd.lib.unused')}</span>}
          {comp.used_by.map(a => (
            <Pill key={a} onClick={() => onOpenAssembly(a)} style={{ cursor: 'pointer' }}>
              <Boxes size={10} strokeWidth={2} /> {a}
            </Pill>
          ))}
        </div>
      </>)}
    </div>
  )
}

function NewAssembly({ project, assemblies, onCreated }: {
  project: string; assemblies: UsdAssemblyInfo[]; onCreated: (name: string) => void
}) {
  const { t: tr } = useI18n()
  const [open, setOpen] = useState(false)
  const [name, setName] = useState('')
  const [source, setSource] = useState('')
  const [busy, setBusy] = useState(false)
  const valid = /^[A-Za-z_][A-Za-z0-9_]*$/.test(name)

  async function create() {
    setBusy(true)
    try {
      const res = await api.createUsdAssembly(project, name, source || undefined)
      toast.success(tr('usd.lib.saved', { name, version: res.version ?? '' }))
      setOpen(false); setName(''); setSource('')
      onCreated(name)
    } catch (e) {
      toast.error(errMsg(e))
    } finally {
      setBusy(false)
    }
  }

  if (!open) {
    return (
      <div style={{ padding: '0 14px 8px' }}>
        <Btn sm ghost onClick={() => setOpen(true)}><Plus size={11} strokeWidth={2} /> {tr('usd.lib.newAssembly')}</Btn>
      </div>
    )
  }
  return (
    <div className="card" style={{ margin: '0 14px 8px', padding: 8, display: 'flex', flexDirection: 'column', gap: 6 }}>
      <input autoFocus value={name} onChange={e => setName(e.target.value)} placeholder={tr('usd.lib.assemblyName')}
        onKeyDown={e => { if (e.key === 'Enter' && valid && !busy) void create() }}
        style={{ ...selectStyle, width: '100%', height: 26, boxSizing: 'border-box', fontFamily: 'var(--mono)' }} />
      <select value={source} onChange={e => setSource(e.target.value)} style={{ ...selectStyle, width: '100%', height: 26 }}>
        <option value="">{tr('usd.lib.blank')}</option>
        {assemblies.map(a => <option key={a.name} value={a.name}>{tr('usd.lib.copyOf', { name: a.name })}</option>)}
      </select>
      <div style={{ display: 'flex', gap: 6, justifyContent: 'flex-end' }}>
        <Btn title={trNow('Annuler', 'Cancel')} sm ghost disabled={busy} onClick={() => setOpen(false)}><X size={11} strokeWidth={2} /></Btn>
        <Btn sm primary disabled={busy || !valid} onClick={() => void create()}>
          <Check size={11} strokeWidth={2} /> {tr('usd.lib.create')}
        </Btn>
      </div>
    </div>
  )
}

function AssemblyDetail({ project, asm, components, onOpenComponent, onChanged }: {
  project: string; asm: UsdAssemblyInfo; components: UsdComponentInfo[]
  onOpenComponent: (name: string) => void; onChanged: () => void
}) {
  const { t: tr } = useI18n()
  const navigate = useNavigate()
  // prim of the row being relinked / renamed
  const [editing, setEditing] = useState<{ prim: string; mode: 'link' | 'rename' } | null>(null)
  const [target, setTarget] = useState('')
  const [newName, setNewName] = useState('')
  const [addComp, setAddComp] = useState('')
  const [addCount, setAddCount] = useState(1)
  const [busy, setBusy] = useState(false)
  const [tab, setTab] = useState<DetailTab>('content')
  useEffect(() => { setEditing(null) }, [asm.file])

  const componentOf = (i: UsdAssemblyInfo['instances'][number]) =>
    components.find(c => c.name === i.component)
  const variantSetsOf = (i: UsdAssemblyInfo['instances'][number]) => Object.entries(componentOf(i)?.variant_sets ?? {})
  const instName = (prim: string) => prim.split('/').pop() ?? prim

  async function publishLayout(dcc: 'houdini' | 'maya') {
    setBusy(true)
    try {
      const res = await api.publishUsdLayout(project, asm.name, dcc)
      toast.success(tr('usd.lib.layoutPublished', {
        layout: res.layout_version, n: res.placements, name: asm.name, version: res.version ?? '' }))
      res.warnings.forEach(w => toast.warning(w))
      onChanged()
    } catch (e) {
      toast.error(errMsg(e))
    } finally {
      setBusy(false)
    }
  }

  async function edit(ops: UsdAssemblyOp[]) {
    setBusy(true)
    try {
      const res = await api.editUsdAssembly(project, asm.name, ops)
      if (res.changed) toast.success(tr('usd.lib.saved', { name: asm.name, version: res.version ?? '' }))
      else toast.info(tr('usd.lib.noChange'))
      res.warnings.forEach(w => toast.warning(w))
      setEditing(null)
      onChanged()
    } catch (e) {
      toast.error(errMsg(e))
    } finally {
      setBusy(false)
    }
  }

  function startLink(i: UsdAssemblyInfo['instances'][number]) {
    setEditing({ prim: i.prim, mode: 'link' })
    setTarget(i.component ?? components[0]?.name ?? '')
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 6, maxWidth: 820 }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
        <Boxes size={15} strokeWidth={1.75} color="var(--ink-3)" />
        <span style={{ fontSize: 14, fontWeight: 600, color: 'var(--ink)' }}>{asm.name}</span>
        {asm.version && <span style={{ ...mono, color: 'var(--ink-3)' }}>{asm.version}</span>}
        {asm.broken > 0 && (
          <span className="lbl" style={{ fontSize: 11, color: 'var(--err)' }}>{tr('usd.lib.brokenCount', { n: asm.broken })}</span>
        )}
        <div style={{ flex: 1 }} />
        <Btn sm ghost onClick={() => navigate('/projects', { state: { openPath: asm.file.replace(/[\\/][^\\/]+$/, '') } })}>
          <FolderOpen size={11} strokeWidth={2} /> {tr('usd.lib.openFolder')}
        </Btn>
        {asm.type && (
          <Btn sm ghost onClick={() => navigate('/production', {
            state: { openFavorite: { project, type: asm.type, name: asm.name, step: 'USD' } },
          })}>
            <ClipboardList size={11} strokeWidth={2} /> {tr('usd.lib.openProduction')}
          </Btn>
        )}
        <OpenInMenu project={project} relPath={projectRelPath(project, asm.file)} />
        <Btn sm ghost onClick={() => copy(asm.file, tr('usd.lib.copied'))} title={asm.file}>
          <Copy size={11} strokeWidth={2} />
        </Btn>
      </div>
      <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
        <span className="lbl" style={{ fontSize: 11, color: 'var(--ink-4)' }} title={asm.layout ?? undefined}>
          {tr('usd.lib.layout')} : {asm.layout_version ?? (asm.layout ? asm.layout.split(/[\\/]/).pop() : tr('usd.lib.noLayout'))}
        </span>
        <div style={{ flex: 1 }} />
        <span className="cap" title={tr('usd.lib.layoutHelp')}>{tr('usd.lib.publishLayout')}</span>
        <Btn sm ghost disabled={busy || asm.instances.length === 0} title={tr('usd.lib.layoutHelp')}
          onClick={() => void publishLayout('houdini')}>
          <Upload size={11} strokeWidth={2} /> Houdini
        </Btn>
        <Btn sm ghost disabled={busy || asm.instances.length === 0} title={tr('usd.lib.layoutHelp')}
          onClick={() => void publishLayout('maya')}>
          <Upload size={11} strokeWidth={2} /> Maya
        </Btn>
      </div>

      <DetailTabs tabs={['content', 'versions', 'composition', 'deps']} tab={tab} onTab={setTab} />

      {tab === 'content' && (<>
      <SecTitle>{tr('usd.lib.add')}</SecTitle>
      <div className="card" style={{ padding: '6px 10px', display: 'flex', gap: 6, alignItems: 'center', flexWrap: 'wrap' }}>
        <select value={addComp} onChange={e => setAddComp(e.target.value)} style={{ ...selectStyle, width: 170 }}>
          <option value="">{tr('usd.lib.components')}</option>
          {components.map(c => <option key={c.name} value={c.name}>{c.name}</option>)}
        </select>
        <span className="cap">{tr('usd.lib.count')}</span>
        <input type="number" min={1} max={500} value={addCount} onChange={e => setAddCount(Math.max(1, Number(e.target.value) || 1))}
          style={{ ...selectStyle, width: 56, fontFamily: 'var(--mono)' }} />
        <div style={{ flex: 1 }} />
        <Btn sm primary disabled={busy || !addComp}
          onClick={() => void edit([{ op: 'add', component: addComp, count: addCount }])}>
          <Plus size={11} strokeWidth={2} /> {tr('usd.lib.add')}
        </Btn>
      </div>

      <SecTitle>{tr('usd.lib.instances')}</SecTitle>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
        {asm.instances.length === 0 && <span className="lbl" style={{ fontSize: 11, color: 'var(--ink-4)' }}>{tr('usd.lib.noInstance')}</span>}
        {asm.instances.map(i => {
          const name = instName(i.prim)
          const rowEdit = editing?.prim === i.prim ? editing.mode : null
          return (
          <div key={`${i.prim}|${i.asset_path}`} className="card" style={{
            padding: '6px 10px', display: 'flex', flexDirection: 'column', gap: 6,
            borderColor: i.broken ? 'var(--err)' : undefined,
          }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <span style={{ ...mono, color: 'var(--ink-2)', flex: 1, minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }} title={i.asset_path}>
                {i.prim.split('/').slice(2).join('/')}
              </span>
              {i.component ? (
                <Pill onClick={() => onOpenComponent(i.component as string)} style={{ cursor: 'pointer' }}>
                  <Box size={10} strokeWidth={2} /> {i.component}
                </Pill>
              ) : (
                <span className="lbl" style={{ fontSize: 11, color: 'var(--ink-4)' }}>{tr('usd.lib.notComponent')}</span>
              )}
              {/* An instance may override the choice made in the asset. */}
              {variantSetsOf(i).map(([set, variants]) => (
                <select key={set} value={i.choices?.[set] ?? ''} disabled={busy}
                  title={`${tr('usd.lib.variant')} ${set}`}
                  onChange={e => void edit([{ op: 'set_choice', name, set, choice: e.target.value }])}
                  style={{ ...selectStyle, width: 110, fontFamily: 'var(--mono)' }}>
                  <option value="">{set} ·</option>
                  {variants.map(v => <option key={v} value={v}>{set} {v}</option>)}
                </select>
              ))}
              {i.broken && (
                <span className="lbl" style={{ fontSize: 11, color: 'var(--err)', display: 'flex', alignItems: 'center', gap: 4 }}>
                  <AlertTriangle size={10} strokeWidth={2} /> {tr('usd.lib.broken')}
                </span>
              )}
              {!rowEdit && (<>
                <Btn sm ghost disabled={busy || components.length === 0} onClick={() => startLink(i)} title={tr('usd.lib.changeLink')}>
                  <Pencil size={10} strokeWidth={2} />
                </Btn>
                <Btn sm ghost disabled={busy} title={tr('usd.lib.rename')}
                  onClick={() => { setEditing({ prim: i.prim, mode: 'rename' }); setNewName(name) }}>Aa</Btn>
                <Btn sm ghost disabled={busy || !i.component} title={tr('usd.lib.duplicate')}
                  onClick={() => void edit([{ op: 'duplicate', name }])}>
                  <CopyPlus size={10} strokeWidth={2} />
                </Btn>
                <Btn sm ghost disabled={busy} title={tr('usd.lib.remove')} onClick={() => void edit([{ op: 'remove', name }])}>
                  <Trash2 size={10} strokeWidth={2} />
                </Btn>
              </>)}
            </div>
            {rowEdit === 'link' && (
              <div style={{ display: 'flex', gap: 6, alignItems: 'center', flexWrap: 'wrap', borderTop: '1px solid var(--rule)', paddingTop: 6 }}>
                <span className="cap">{tr('usd.lib.components')}</span>
                <select value={target} onChange={e => setTarget(e.target.value)} style={{ ...selectStyle, width: 160 }}>
                  {components.map(c => <option key={c.name} value={c.name}>{c.name}</option>)}
                </select>
                <div style={{ flex: 1 }} />
                <Btn sm primary disabled={busy || !target}
                  onClick={() => void edit([{ op: 'relink', name, component: target }])}>
                  <Check size={11} strokeWidth={2} /> {tr('usd.lib.apply')}
                </Btn>
                <Btn title={trNow('Annuler', 'Cancel')} sm ghost disabled={busy} onClick={() => setEditing(null)}><X size={11} strokeWidth={2} /></Btn>
              </div>
            )}
            {rowEdit === 'rename' && (
              <div style={{ display: 'flex', gap: 6, alignItems: 'center', borderTop: '1px solid var(--rule)', paddingTop: 6 }}>
                <input autoFocus value={newName} onChange={e => setNewName(e.target.value)}
                  onKeyDown={e => { if (e.key === 'Enter' && newName && newName !== name) void edit([{ op: 'rename', name, new_name: newName }]) }}
                  style={{ ...selectStyle, flex: 1, fontFamily: 'var(--mono)' }} />
                <Btn sm primary disabled={busy || !/^[A-Za-z_][A-Za-z0-9_]*$/.test(newName) || newName === name}
                  onClick={() => void edit([{ op: 'rename', name, new_name: newName }])}>
                  <Check size={11} strokeWidth={2} /> {tr('usd.lib.apply')}
                </Btn>
                <Btn title={trNow('Annuler', 'Cancel')} sm ghost disabled={busy} onClick={() => setEditing(null)}><X size={11} strokeWidth={2} /></Btn>
              </div>
            )}
          </div>
          )
        })}
      </div>
      </>)}

      {tab === 'versions' && <VersionsView versions={asm.versions} current={asm.version} />}
      {tab === 'composition' && <CompositionView project={project} file={asm.file} />}

      {tab === 'deps' && (<>
        <SecTitle>{tr('usd.deps.components')}</SecTitle>
        <div style={{ display: 'flex', gap: 4, flexWrap: 'wrap' }}>
          {[...new Set(asm.instances.map(i => i.component).filter(Boolean))].map(c => (
            <Pill key={c as string} onClick={() => onOpenComponent(c as string)} style={{ cursor: 'pointer' }}>
              <Box size={10} strokeWidth={2} /> {c}
            </Pill>
          ))}
          {asm.instances.length === 0 && <span className="lbl" style={{ fontSize: 11, color: 'var(--ink-4)' }}>-</span>}
        </div>

        <SecTitle>{tr('usd.lib.layout')}</SecTitle>
        <span style={{ ...mono, color: 'var(--ink-3)' }} title={asm.layout ?? undefined}>
          {asm.layout ? asm.layout.split(/[\\/]/).pop() : tr('usd.lib.noLayout')}
        </span>
      </>)}
    </div>
  )
}

// ── detail views shared by assets and decors ─────────────────────────────────

function DetailTabs({ tabs, tab, onTab }: { tabs: DetailTab[]; tab: DetailTab; onTab: (t: DetailTab) => void }) {
  const { t: tr } = useI18n()
  return (
    <div style={{ display: 'flex', gap: 4, borderBottom: '1px solid var(--rule)', paddingBottom: 6 }}>
      {tabs.map(t => (
        <Pill key={t} active={tab === t} onClick={() => onTab(t)} style={{ cursor: 'pointer' }}>{tr(`usd.tab.${t}`)}</Pill>
      ))}
    </div>
  )
}

// Version history: newest first, the one LIVE points at is marked.
function VersionsView({ versions, current }: { versions: string[]; current: string | null }) {
  const { t: tr } = useI18n()
  if (versions.length === 0) return <span className="lbl" style={{ fontSize: 11, color: 'var(--ink-4)' }}>-</span>
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 3 }}>
      {[...versions].reverse().map(v => (
        <div key={v} className="card" style={{ padding: '5px 10px', display: 'flex', alignItems: 'center', gap: 8 }}>
          <span style={{ ...mono, color: v === current ? 'var(--accent-hi)' : 'var(--ink-2)' }}>{v}</span>
          {v === current && <span className="lbl" style={{ fontSize: 11, color: 'var(--accent-hi)' }}>{tr('usd.versions.current')}</span>}
        </div>
      ))}
    </div>
  )
}

// Composition of the published file, read by the backend with pxr (read only).
function CompositionView({ project, file }: { project: string; file: string | null }) {
  const { t: tr } = useI18n()
  const [comp, setComp] = useState<UsdComposition | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    setComp(null); setError('')
    if (!file) return
    api.getUsdComposition(project, file)
      .then(setComp)
      .catch(e => setError(errMsg(e)))
  }, [project, file])

  if (!file) return <span className="lbl" style={{ fontSize: 11, color: 'var(--ink-4)' }}>{tr('usd.comp.empty')}</span>
  if (error) return <span className="lbl" style={{ fontSize: 11, color: 'var(--err)' }}>{error}</span>
  if (!comp) return <span className="lbl" style={{ fontSize: 11, color: 'var(--ink-4)' }}>...</span>
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
      <div className="card" style={{ padding: '6px 10px', display: 'flex', flexDirection: 'column', gap: 2 }}>
        {comp.tree ? <PrimRow node={comp.tree} depth={0} /> : <span className="lbl" style={{ fontSize: 11 }}>-</span>}
      </div>
      <SecTitle>{tr('usd.comp.layers')}</SecTitle>
      <div className="card" style={{ padding: '6px 10px', display: 'flex', flexDirection: 'column', gap: 2 }}>
        {comp.layers.map(l => (
          <span key={l.path} style={{ ...mono, color: l.root ? 'var(--ink-2)' : 'var(--ink-3)' }}>
            {l.root ? '* ' : '  '}{l.path}
          </span>
        ))}
      </div>
    </div>
  )
}

function PrimRow({ node, depth }: { node: UsdPrimNode; depth: number }) {
  const { t: tr } = useI18n()
  const vsets = Object.entries(node.variant_sets)
  return (
    <>
      <div style={{ display: 'flex', alignItems: 'center', gap: 6, paddingLeft: depth * 14 }}>
        <span style={{ ...mono, color: 'var(--ink)' }}>{node.name || '/'}</span>
        {node.type && <span className="lbl" style={{ fontSize: 11, color: 'var(--ink-3)' }}>{node.type}</span>}
        {node.kind && <Pill>{node.kind}</Pill>}
        {node.purpose && node.purpose !== 'default' && (
          <span className="lbl" style={{ fontSize: 11, color: 'var(--ink-4)' }}>{node.purpose}</span>
        )}
        {vsets.map(([name, v]) => (
          <span key={name} className="lbl" style={{ fontSize: 11, color: 'var(--accent-hi)' }}>
            {name} = {v.selection || '-'} ({v.variants.length})
          </span>
        ))}
        {node.arcs.map((a, i) => (
          <span key={i} className="lbl" title={a.asset} style={{ fontSize: 11, color: 'var(--ink-4)' }}>
            {a.arc} {a.asset.split('/').pop()}
          </span>
        ))}
        {node.instanceable && (
          <span className="lbl" style={{ fontSize: 11, color: 'var(--ink-4)' }}>{tr('usd.comp.instanced')}</span>
        )}
      </div>
      {node.children.map(c => <PrimRow key={c.path} node={c} depth={depth + 1} />)}
      {node.truncated && !node.instanceable && (
        <span className="lbl" style={{ fontSize: 11, color: 'var(--ink-4)', paddingLeft: (depth + 1) * 14 }}>
          {tr('usd.comp.more')}
        </span>
      )}
    </>
  )
}
