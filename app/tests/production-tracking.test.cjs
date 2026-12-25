// Run with node --test app/tests/production-tracking.test.cjs. No additional test dependency.
const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const source = fs.readFileSync(path.join(__dirname, '../src/pages/Production/tracking.ts'), 'utf8')
const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 } }).outputText
const mod = { exports: {} }
new Function('exports', 'require', 'module', compiled)(mod.exports, require, mod)
const m = mod.exports
const task = (id, name, tokens = [name], subs = []) => ({ id, name, order: 0, step_tokens: tokens, known_tasks: subs })
const anim = task('seq-anim', 'anim', ['anim'], ['block', 'polish'])
const fixture = () => ({ version: 1, sequences: [{ id: 'seq', name: '0010', order: 0, steps: [anim], assets: [{ id: 'a', ref: 'hero', count: 2 }] }], shots: [{ id: 'sh', name: '0020', seq_id: 'seq', order: 0, inherit_steps: true, inherit_assets: true, steps: [], assets: [{ id: 'b', ref: 'set' }] }], assets: [{ id: 'a', type: 'char', name: 'hero', order: 0, group_id: null, steps: [task('rig', 'rig')], step_details: { rig: { completion: 100 } } }, { id: 'b', type: 'env', name: 'set', order: 1, group_id: null, steps: [] }], asset_groups: [] })
const dep = id => m.DEFAULT_DEPARTMENTS.find(d => d.id === id)

test('empty and legacy projects get department columns without mutating their metadata', () => {
  const s = { version: 1, assets: [], shots: [], sequences: [], asset_groups: [] }
  assert.equal(m.trackingDepartments(s, 'shot').length, 7)
  assert.equal(m.trackingDepartments(s, 'asset').length, 4)
  assert.equal(s.tracking, undefined)
})
test('shot tasks inherit templates but never sequence approval', () => {
  const s = fixture(); s.sequences[0].step_details = { anim: { status: 'APPROVED' } }
  assert.equal(m.departmentStatus(s, s.shots[0], dep('anim')), 'TODO')
  assert.equal(m.departmentStatus(s, s.shots[0], dep('layout')), 'N/A')
  assert.equal(s.shots[0].steps.length, 0)
})
test('materializing an inherited task is idempotent and keeps independent ids and arrays', () => {
  const s = fixture(); const next = m.ensureTrackingTask(s, 'sh', anim)
  assert.notEqual(next.shots[0].steps[0].id, anim.id)
  assert.notEqual(next.shots[0].steps[0].known_tasks, anim.known_tasks)
  assert.equal(m.ensureTrackingTask(next, 'sh', anim).shots[0].steps.length, 1)
  assert.equal(s.shots[0].steps.length, 0)
})
test('N/A departments can materialize tasks for assets and shots', () => {
  const s = fixture()
  assert.equal(m.ensureTrackingTask(s, 'b', task('new', 'geo')).assets[1].steps[0].name, 'geo')
  assert.equal(m.ensureTrackingTask(s, 'sh', task('new', 'layout')).shots[0].steps[0].name, 'layout')
})
test('casting supports several assets, inherited counts and own overrides', () => {
  const s = fixture()
  assert.deepEqual(m.effectiveCasting(s, s.shots[0]).map(l => l.id), ['b', 'a'])
  s.shots[0].assets.push({ id: 'a', ref: 'hero', count: 3 })
  assert.equal(m.effectiveCasting(s, s.shots[0]).filter(l => l.id === 'a').length, 1)
  assert.equal(m.effectiveCasting(s, s.shots[0])[1].count, 3)
  s.shots[0].inherit_assets = false
  assert.equal(m.effectiveCasting(s, s.shots[0]).length, 2)
})
test('100% completion is WIP and does not satisfy approval dependencies', () => {
  const s = fixture()
  assert.equal(m.detailStatus({ completion: 100 }), 'WIP')
  assert.equal(m.dependencyReady(s, { entity_id: 'a', step: 'rig' }), false)
})
test('status patches preserve notes/comments and only affect the selected subtask', () => {
  const s = fixture(); s.shots[0].step_details = { 'anim|block': { notes: 'Keep', comments: [{ id: 'c' }] } }
  const next = m.patchTrackingDetail(s, 'sh', anim, 'block', 'RTK')
  assert.equal(next.shots[0].step_details['anim|block'].status, 'RTK')
  assert.equal(next.shots[0].step_details['anim|block'].notes, 'Keep')
  assert.equal(next.shots[0].step_details['anim|block'].comments[0].id, 'c')
  assert.equal(m.departmentStatus(next, next.shots[0], dep('anim')), 'RTK')
  assert.equal(s.shots[0].step_details['anim|block'].status, undefined)
})
test('all subtasks must be reviewed before department approval', () => {
  let s = fixture(); s = m.patchTrackingDetail(s, 'sh', anim, 'block', 'APPROVED')
  assert.equal(m.departmentStatus(s, s.shots[0], dep('anim')), 'WIP')
  s = m.patchTrackingDetail(s, 'sh', anim, 'polish', 'APPROVED')
  assert.equal(m.departmentStatus(s, s.shots[0], dep('anim')), 'APPROVED')
})
test('multiple tasks aggregate retakes before approval', () => {
  const s = fixture(); s.shots[0].steps = [task('one', 'anim'), task('two', 'charAnim', ['anim'])]
  s.shots[0].step_details = { anim: { status: 'APPROVED' }, charAnim: { status: 'RTK' } }
  assert.equal(m.departmentStatus(s, s.shots[0], dep('anim')), 'RTK')
})
test('unknown statuses remain visible and never resolve blockers', () => {
  const s = fixture(); s.assets[0].step_details.rig.status = 'LEGACY_REVIEW'
  assert.equal(m.departmentStatus(s, s.assets[0], dep('rig')), 'LEGACY_REVIEW')
  assert.equal(m.dependencyReady(s, { entity_id: 'a' }), false)
})
test('subtask review clears an obsolete parent approval and preserves parent notes', () => {
  const s = fixture(); s.shots[0].step_details = { anim: { status: 'APPROVED', notes: 'Keep' } }
  const next = m.patchTrackingDetail(s, 'sh', anim, 'polish', 'RTK')
  assert.equal(m.departmentStatus(next, next.shots[0], dep('anim')), 'RTK')
  assert.equal(next.shots[0].step_details.anim.notes, 'Keep')
  assert.equal(next.shots[0].step_details.anim.status, undefined)
})
test('unknown subtask statuses stay visible', () => {
  const s = fixture(); s.shots[0].step_details = { 'anim|block': { status: 'LEGACY_REVIEW' } }
  assert.equal(m.departmentStatus(s, s.shots[0], dep('anim')), 'LEGACY_REVIEW')
})
test('sequence locks protect shots while assets remain editable', () => {
  const s = fixture(); s.sequences[0].locked = { by: 'QA', at: '2026-10-02' }
  assert.equal(m.trackingLocked(s, s.shots[0]), true)
  assert.equal(m.trackingLocked(s, s.assets[0]), false)
})
test('dependencies on assets, shots and departments expose missing and unapproved targets', () => {
  const s = fixture(); s.shots[0].dependencies = [{ entity_id: 'a', step: 'rig' }, { entity_id: 'gone' }]
  const d = { ...dep('anim'), depends_on: ['layout'] }
  assert.deepEqual(m.blockers(s, s.shots[0], d), ['hero · rig', 'Lien manquant (gone)', 'Layout'])
  s.assets[0].step_details.rig.status = 'APPROVED'
  assert.equal(m.blockers(s, s.shots[0], d).length, 2)
  assert.equal(m.dependencyReady(s, { entity_id: 'b' }), false)
})
test('configured departments are authoritative and preserve unmapped tasks without restoring deleted columns', () => {
  const s = fixture(); s.tracking = { departments: [{ ...dep('anim'), active: false, statuses: ['WIP', 'APPROVED'] }] }
  s.shots[0].steps.push(task('custom', 'matchmove'))
  const columns = m.trackingDepartments(s, 'shot')
  assert.equal(columns.find(d => d.id === 'anim').active, false)
  assert.equal(columns.find(d => d.id === 'anim').fixed, true)
  assert.equal(columns.length, 1)
  assert.equal(s.shots[0].steps.at(-1).name, 'matchmove')
  assert.equal(s.tracking.departments.length, 1)
})

test('fixed departments display TODO without materializing tasks; optional departments stay empty', () => {
  const s = fixture(), t = task('fx', 'fx')
  assert.equal(m.trackingTaskStatus(s.shots[0], t, { ...dep('fx'), fixed: true }), 'TODO')
  assert.equal(m.trackingTaskStatus(s.shots[0], t, dep('fx')), '')
  assert.equal(s.shots[0].steps.length, 0)
  s.shots[0].step_details = { fx: { status: 'TODO' } }
  assert.equal(m.trackingTaskStatus(s.shots[0], t, dep('fx')), 'TODO')
})
test('optional department review appears after an explicit subtask status', () => {
  const s = fixture(), t = task('fx', 'fx', ['fx'], ['sim'])
  s.shots[0].step_details = { 'fx|sim': { status: 'RTK' } }
  assert.equal(m.trackingTaskStatus(s.shots[0], t, dep('fx')), 'RTK')
})
test('Mine matches exact task or subtask assignments case insensitively', () => {
  const s = fixture(), e = s.shots[0]
  e.step_details = { 'anim|block': { assignee: ' Tom ' }, animation: { assignee: 'OTHER' }, fx: { assignee: 'MILO' } }
  assert.equal(m.taskAssignedTo(e, anim, 'tom'), true)
  assert.equal(m.taskAssignedTo(e, anim, 'MILO'), false)
  assert.equal(m.taskAssignedTo(e, anim, ''), false)
  assert.equal(m.taskAssignedTo(e, task('fx', 'fx'), 'MILO'), true)
})
test('department reordering preserves configuration objects and does not change production tasks', () => {
  const deps = m.DEFAULT_DEPARTMENTS.filter(d => d.scope === 'shot')
  const next = m.moveDepartment(deps, 'anim', 'layout')
  assert.deepEqual(next.slice(0, 2).map(d => d.id), ['anim', 'layout'])
  assert.equal(next[0], deps[1])
  assert.equal(deps[0].id, 'layout')
  assert.equal(m.moveDepartment(deps, 'missing', 'layout'), deps)
})
test('deleted departments stay deleted even with their tasks and reviews still present', () => {
  const s = fixture(); s.tracking = { departments: [] }
  assert.deepEqual(m.trackingDepartments(s, 'shot'), [])
  assert.deepEqual(m.trackingDepartments(s, 'asset'), [])
  assert.equal(s.sequences[0].steps[0].name, 'anim')
  assert.equal(s.assets[0].step_details.rig.completion, 100)
})
