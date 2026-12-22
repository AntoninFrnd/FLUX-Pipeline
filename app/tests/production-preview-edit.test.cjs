// Timeline preview + auto edit (app/src/pages/Production/previewEdit.ts).
const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const { loadSrc } = require('./_ts_loader.cjs')
const load = name => loadSrc('pages/Production/' + name)
const m = load('previewEdit')
const task = (name) => ({ id: name, name, order: 0, step_tokens: [name], known_tasks: [] })
const state = () => ({
  version: 1,
  sequences: [{ id: 's2', name: '020', order: 1, steps: [], assets: [] }, { id: 's1', name: '010', order: 0, steps: [task('anim')], assets: [] }],
  shots: [
    { id: 'b', seq_id: 's1', name: '020', order: 1, inherit_steps: true, inherit_assets: true, steps: [], assets: [], frame_start: 1001, frame_end: 1024 },
    { id: 'a', seq_id: 's1', name: '010', order: 0, inherit_steps: true, inherit_assets: true, steps: [], assets: [] },
    { id: 'c', seq_id: 's2', name: '010', order: 0, inherit_steps: false, inherit_assets: true, steps: [task('previz')], assets: [] },
  ],
  assets: [], asset_groups: [],
})
const media = (taskTok) => ({ step: taskTok, rel_path: `x/${taskTok}`, file: 'LAST.mp4', ext: '.mp4', kind: 'video', version: 'v001', version_file: 'v001.mp4', version_count: 1, abs_path: `C:/p/${taskTok}.mp4` })

test('candidates go from storyboard to the last department, custom tasks after', () => {
  const s = state()
  const tokens = m.previewCandidates(s, s.shots[2]).map(c => c.token)
  assert.deepEqual(tokens.slice(0, 3), ['storyboard', 'sb', 'animatic'])
  assert.ok(tokens.indexOf('layout') < tokens.indexOf('anim'))
  assert.ok(tokens.indexOf('anim') < tokens.indexOf('comp'))
  assert.equal(tokens[tokens.length - 1], 'previz')
})

test('auto shows the most advanced stage, a department only itself, all shows everything', () => {
  const s = state(), cands = m.previewCandidates(s, s.shots[1])
  const list = [media('anim'), media('storyboard'), media('layout')]
  assert.deepEqual(m.pickMedia(list, cands, 'auto').map(x => x.step), ['anim'])
  assert.deepEqual(m.pickMedia(list, cands, 'storyboard').map(x => x.step), ['storyboard'])
  assert.deepEqual(m.pickMedia(list, cands, 'all').map(x => x.step), ['storyboard', 'layout', 'anim'])
  assert.deepEqual(m.pickMedia(list, cands, 'comp'), [])
  assert.deepEqual(m.pickMedia([], cands, 'auto'), [])
})

test('source picker lists each stage once after Auto and Tout', () => {
  const s = state(), opts = m.previewSources(m.previewCandidates(s, s.shots[1]))
  assert.deepEqual(opts.slice(0, 3).map(o => o.id), ['auto', 'all', 'storyboard'])
  assert.equal(new Set(opts.map(o => o.id)).size, opts.length)
})

test('source picker only offers stages that hold media', () => {
  const s = state()
  const groups = m.mediaGroups(s, s.shots, { a: [media('anim')], c: [media('previz')] })
  assert.ok(!groups.some(g => g.id === 'storyboard' || g.id === 'animatic'))
  assert.equal(groups.length, 2)
})

test('a shot department choice wins in the edit, falls back when empty', () => {
  const s = state()
  s.shots[1].preview_source = 'storyboard'
  const previews = { a: [media('anim'), media('storyboard')] }
  assert.equal(m.pickShotMedia(s, s.shots[1], previews, 'auto').step, 'storyboard')
  s.shots[1].preview_source = 'comp'
  assert.equal(m.pickShotMedia(s, s.shots[1], previews, 'auto').step, 'anim')
})

test('origin picks ref or publish per task, auto prefers ref, version swaps the file', () => {
  const s = state(), cands = m.previewCandidates(s, s.shots[1])
  const ref = { ...media('anim'), source: 'ref', versions: [{ version: 'v002', file: 'v002.mp4' }, { version: 'v001', file: 'v001.mp4' }] }
  const pub = { ...media('anim'), file: 'A_LAST.mp4', abs_path: 'C:/p/A_LAST.mp4', rel_path: 'x/pub', source: 'publish',
    versions: [{ version: 'v002', file: 'A_v002.mp4' }, { version: 'v001', file: 'A_v001.mp4' }] }
  const list = [ref, pub]
  assert.deepEqual(m.pickMedia(list, cands, 'auto').map(x => x.source), ['ref'])
  assert.deepEqual(m.pickMedia([pub], cands, 'auto').map(x => x.source), ['publish'])
  assert.deepEqual(m.pickMedia(list, cands, 'auto', 'publish').map(x => x.source), ['publish'])
  assert.deepEqual(m.pickMedia([pub], cands, 'auto', 'ref'), [])
  const sh = s.shots[1], previews = { a: list }
  assert.equal(m.pickShotMedia(s, sh, previews, 'auto').source, 'ref')
  assert.equal(m.pickShotMedia(s, sh, previews, 'auto', 'publish').source, 'publish')
  sh.preview_origin = 'publish'; sh.preview_version = 'v001'
  const v = m.pickShotMedia(s, sh, previews, 'auto', 'ref')
  assert.deepEqual([v.source, v.file, v.version, v.abs_path], ['publish', 'A_v001.mp4', 'v001', 'C:/p/A_v001.mp4'])
  sh.preview_version = 'v009'                       // missing version: LAST
  assert.equal(m.pickShotMedia(s, sh, previews, 'auto').file, 'A_LAST.mp4')
})

test('montage follows sequence then shot order, keeps gaps and durations', () => {
  const s = state()
  const frames = sh => (typeof sh.frame_end === 'number' ? sh.frame_end - sh.frame_start + 1 : 50)
  const clips = m.buildMontage(s, { a: [media('anim')], c: [media('previz')] }, 'auto', 24, frames)
  assert.deepEqual(clips.map(c => `${c.seq}/${c.shot}`), ['010/010', '010/020', '020/010'])
  assert.equal(clips[1].media, null)
  assert.equal(clips[1].frames, 24)
  assert.equal(clips[1].seconds, 1)
  assert.equal(m.buildMontage(s, {}, 'all', 24, frames, 's2').length, 1)
})
