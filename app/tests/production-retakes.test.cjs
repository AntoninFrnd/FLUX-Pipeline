const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const { loadSrc } = require('./_ts_loader.cjs')
const load = name => loadSrc('pages/Production/' + name)

const rows = load('tableRows'), tracking = load('tracking'), actions = load('taskActions')
const task = { id: 'light', name: 'light', order: 0, step_tokens: ['light'], known_tasks: ['pass'] }
const dep = { id: 'lighting', scope: 'shot', name: 'Lighting', active: true, fixed: true, step_tokens: ['light'], statuses: ['TODO', 'WIP', 'WFA', 'RTK', 'APPROVED'], depends_on: [] }
const fixture = () => ({ version: 1, assets: [], asset_groups: [], sequences: ['a','b'].map((id,order) => ({ id, name: 'SEQ'+id, order, steps: [task], assets: [] })), shots: [['a','TODO'],['a','RTK'],['b','WIP'],['b','APPROVED']].map(([seq_id,status],order) => ({ id: 'sh'+order, name: 'SHOT'+order, seq_id, order, inherit_steps: true, steps: [], assets: [], step_details: { light: { status, notes: 'Keep', assignee: 'TOM', comments: [{ id: 'c', text: 'Keep' }] } } })) })

test('department sort prioritizes the chosen status, preserving sequence blocks and source order metadata', () => {
  const s = fixture(), original = JSON.stringify(s)
  const groups = rows.productionRowGroups(s, s.shots, 'shot', [dep], { id: dep.id, first: 'APPROVED' })
  assert.deepEqual(groups.map(g => g.id), ['b','a'])
  assert.deepEqual(groups[0].entities.map(e => e.id), ['sh3','sh2'])
  assert.deepEqual(groups[1].entities.map(e => e.id), ['sh0','sh1'])
  assert.equal(JSON.stringify(s), original)
  assert.deepEqual(rows.productionRowGroups(s, s.shots, 'shot', [dep], null).map(g => g.id), ['a','b'])
})
test('virtual fixed TODO, optional empty, custom statuses and multiple tasks sort consistently', () => {
  const s = fixture(), sh = { ...s.shots[0], step_details: {}, inherit_steps: false }
  assert.equal(rows.departmentRank(s, sh, dep, 'TODO'), 0)
  assert.equal(rows.departmentRank(s, sh, { ...dep, fixed: false }, 'TODO'), dep.statuses.length + 1)
  sh.steps = [{ ...task, id: 'a', name: 'lightA' }, { ...task, id: 'b', name: 'lightB' }]
  sh.step_details = { lightA: { status: 'CUSTOM' }, lightB: { status: 'RTK' } }
  assert.equal(rows.departmentRank(s, sh, { ...dep, statuses: [...dep.statuses, 'CUSTOM'] }, 'CUSTOM'), 0)
})
test('empty sequences are retained only when requested; missing sequence rows remain reachable', () => {
  const s = fixture()
  assert.equal(rows.productionRowGroups(s, [], 'shot', [dep], null).length, 0)
  assert.equal(rows.productionRowGroups(s, [], 'shot', [dep], null, s.sequences).length, 2)
  const groups = rows.productionRowGroups(s, [{ ...s.shots[0], seq_id: 'missing' }], 'shot', [dep], null)
  assert.equal(groups[0].sequence, null)
  assert.equal(groups[0].entities.length, 1)
})
test('asset sorting uses the same review rules without sequence blocks', () => {
  const s = fixture(); s.assets = s.shots.map(({ seq_id, ...shot }) => ({ ...shot, type: 'char', group_id: null, steps: [task] }))
  const groups = rows.productionRowGroups(s, s.assets, 'asset', [dep], { id: dep.id, first: 'RTK' })
  assert.equal(groups.length, 1)
  assert.equal(groups[0].sequence, null)
  assert.equal(groups[0].entities[0].id, 'sh1')
})
test('clearing a fixed badge retains task structure, content and artist, including locked templates', () => {
  const s = fixture(); s.shots[0].locked = true
  const next = actions.clearTaskBadge(s, 'sh0', task)
  assert.deepEqual(next.shots[0].steps, [])
  assert.deepEqual(next.shots[0].step_details.light, { ...s.shots[0].step_details.light, status: '' })
  assert.equal(tracking.trackingTaskStatus(next.shots[0], task, dep), '')
  assert.notEqual(tracking.departmentStatus(next, next.shots[0], dep), 'APPROVED')
  assert.equal(s.shots[0].step_details.light.status, 'TODO')
  const restored = actions.setTaskStatus(next, next.shots[0], task, '', 'WIP')
  assert.equal(tracking.trackingTaskStatus(restored.shots[0], task, dep), 'WIP')
})
test('subtask badge clearing supersedes parent approval and later review restores aggregation', () => {
  const s = fixture(); s.shots[0].step_details = { light: { status: 'APPROVED', notes: 'Parent' }, 'light|pass': { status: 'APPROVED', assignee: 'TOM', notes: 'Sub' } }
  const next = actions.clearTaskBadge(s, 'sh0', task, 'pass')
  assert.deepEqual(next.shots[0].step_details.light, { notes: 'Parent' })
  assert.deepEqual(next.shots[0].step_details['light|pass'], { status: '', assignee: 'TOM', notes: 'Sub' })
  assert.notEqual(tracking.taskStatus(next.shots[0], task), 'APPROVED')
  const cleared = actions.clearTaskBadge(s, 'sh0', task)
  const restored = actions.setTaskStatus(cleared, cleared.shots[0], task, 'pass', 'WIP')
  assert.equal(tracking.taskStatus(restored.shots[0], task), 'WIP')
})
test('a retake comment sends the task back and keeps its other fields', () => {
  const s = fixture()
  const details = actions.sendToRetake(s, s.shots[0], task, '').shots[0].step_details
  assert.deepEqual(details.light, { ...s.shots[0].step_details.light, status: 'RTK' })
  const onPass = actions.sendToRetake(s, s.shots[0], task, 'pass').shots[0].step_details
  assert.equal(onPass['light|pass'].status, 'RTK')
  assert.equal(actions.sendToRetake(s, s.shots[0], task, '', ['TODO', 'WIP']), s)
})
test('an empty page names the first thing to create', () => {
  const s = fixture()
  assert.equal(tracking.firstToCreate(s, 'asset'), 'asset')
  assert.equal(tracking.firstToCreate(s, 'shot'), null)
  assert.equal(tracking.firstToCreate({ ...s, shots: [] }, 'shot'), 'shot')
  assert.equal(tracking.firstToCreate({ ...s, shots: [], sequences: [] }, 'shot'), 'seq')
})
