const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const { loadSrc } = require('./_ts_loader.cjs')
const load = name => loadSrc('pages/Production/' + name)
const m = load('taskActions')
const task = { id: 'task', name: 'animation', step_tokens: ['anim'], known_tasks: ['block'], order: 0 }
const fixture = () => ({ version: 1, sequences: [{ id: 'seq', name: '0010', order: 0, steps: [task], assets: [] }], shots: [{ id: 'sh', name: '0020', seq_id: 'seq', order: 0, inherit_steps: true, steps: [], assets: [], step_details: { 'animation|block': { notes: 'Keep', status: 'RTK' } } }], assets: [{ id: 'hero', type: 'char', name: 'hero', group_id: null, order: 0, steps: [task] }], asset_groups: [] })

test('assigning inherited task materializes only the shot and preserves review and notes', () => {
  const s = fixture(), next = m.patchTaskArtist(s, 'sh', task, 'block', 'ANTOINE')
  assert.deepEqual(next.shots[0].step_details['animation|block'], { notes: 'Keep', status: 'RTK', assignee: 'ANTOINE' })
  assert.notEqual(next.shots[0].steps[0].id, task.id)
  assert.equal(next.sequences[0].step_details, undefined)
  assert.equal(s.shots[0].steps.length, 0)
})
test('sequence review and subtask assignment preserve other details', () => {
  let s = fixture(); s.sequences[0].step_details = { animation: { notes: 'Sequence notes', status: 'APPROVED' } }
  s = m.setTaskStatus(s, s.sequences[0], task, 'block', 'RTK')
  assert.deepEqual(s.sequences[0].step_details.animation, { notes: 'Sequence notes' })
  s = m.patchTaskArtist(s, 'seq', task, 'block', 'TOM')
  assert.deepEqual(s.sequences[0].step_details['animation|block'], { status: 'RTK', assignee: 'TOM' })
})
test('publisher prefill fills the entity and the step, task and variant left empty', () => {
  const s = fixture()
  assert.deepEqual(m.taskPublisherPrefill('QA', s, s.assets[0], task), { project: 'QA', mode: 'asset', sel: { type: 'char', name: 'hero', step: 'anim', task: '', variant: '' } })
  assert.deepEqual(m.taskPublisherPrefill('QA', s, s.shots[0], task), { project: 'QA', mode: 'shot', sel: { seq: '0010', shot: '0020', step: 'anim', task: '', variant: '' } })
})
test('batch shots use selected sequence, default next ten, and independent metadata', () => {
  const s = fixture(); let i = 0
  const next = m.createShotBatch(s, 'seq', 3, '', '', 'Opening', () => `new${++i}`)
  assert.deepEqual(next.shots.map(s => s.name), ['0020', '0030', '0040', '0050'])
  assert.equal(next.shots[1].label, 'Opening')
  assert.notEqual(next.shots[1].steps, next.shots[2].steps)
  assert.equal(s.shots.length, 1)
})
test('batch numbering preserves secondary digit and inserts in numerical order', () => {
  const next = m.createShotBatch(fixture(), 'seq', 2, '1', '5', '', () => 'new')
  assert.deepEqual(next.shots.map(s => [s.name, s.order]), [['0015', 0], ['0020', 1], ['0025', 2]])
})
test('batch creation preserves the relative timeline order of existing shots', () => {
  const s = fixture()
  s.shots.push({ ...s.shots[0], id: 'first', name: '0040', order: -1 })
  const next = m.createShotBatch(s, 'seq', 2, '5', '', '', () => 'new')
  assert.deepEqual(next.shots.map(s => s.name), ['0040', '0020', '0050', '0060'])
})
test('batch creation rejects duplicates, invalid count, range, missing and locked sequences atomically', () => {
  const s = fixture()
  assert.throws(() => m.createShotBatch(s, 'seq', 3, '1', '', '', () => 'new'), /existe/)
  for (const count of [0, 1001, 1.5, NaN]) assert.throws(() => m.createShotBatch(s, 'seq', count, '', '', '', () => 'new'))
  assert.throws(() => m.createShotBatch(s, 'seq', 3, '999', '9', '', () => 'new'))
  assert.throws(() => m.createShotBatch(s, 'missing', 1, '', '', '', () => 'new'))
  s.sequences[0].locked = { by: 'TOM', at: '2026-10-02' }
  assert.throws(() => m.createShotBatch(s, 'seq', 1, '', '', '', () => 'new'), /verrouillée/)
  assert.equal(s.shots.length, 1)
})
