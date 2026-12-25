// Which software a project file is offered to, and what a double click does
// (pages/folder_manager/open_in.ts): FLUX imports a scene, it never opens it.
const test = require('node:test')
const assert = require('node:assert/strict')
const { loadSrc } = require('./_ts_loader.cjs')

const { doubleClickTarget, importTargets } = loadSrc('pages/folder_manager/open_in')

const BOTH = { Maya: { connected: true }, Houdini: { connected: true } }
const softs = (rel, dccStatus = BOTH, loadTargets = null) =>
  importTargets({ project: 'P', rel, dccStatus, loadTargets }).map(t => t.soft)

test('a scene is only offered to its own software', () => {
  assert.deepEqual(softs('shots/a.ma'), ['Maya', 'Maya'])
  assert.deepEqual(softs('shots/a.MB'), ['Maya', 'Maya'])
  for (const ext of ['hip', 'hiplc', 'hipnc']) assert.deepEqual(softs(`shots/a.${ext}`), ['Houdini'])
})

test('a file no software reads, or with nothing open, has no target', () => {
  assert.deepEqual(softs('notes.txt'), [])
  assert.deepEqual(softs('a.ma', {}), [])
})

test('a link is offered like the file it names', () => {
  assert.deepEqual(softs('a_live.abc.link'), softs('a_live.abc'))
  assert.deepEqual(softs('a_live.png.link', { Blender: { connected: true } }), ['Blender', 'Photoshop'])
})

test('exchange formats go to both', () => {
  for (const ext of ['fbx', 'abc', 'obj']) {
    assert.deepEqual([...new Set(softs(`a.${ext}`))], ['Houdini', 'Maya'])
  }
  assert.ok(softs('a.bgeo.sc').every(soft => soft === 'Houdini'))
})

test('double click imports when one software fits, else lets the artist choose', () => {
  const targets = (rel, dccStatus) => importTargets({ project: 'P', rel, dccStatus, loadTargets: null })
  assert.equal(doubleClickTarget(targets('a.hip', BOTH)).label, 'Houdini')
  assert.equal(doubleClickTarget(targets('a.abc', { Houdini: { connected: true } })).label, 'Houdini')
  assert.equal(doubleClickTarget(targets('a.abc', BOTH)), 'choose')
  assert.equal(doubleClickTarget([]), null)
})

test('Maya imports first and offers a reference', () => {
  const targets = importTargets({ project: 'P', rel: 'a.ma', dccStatus: BOTH, loadTargets: null })
  assert.match(targets[1].label, /Référence|Reference/)
  assert.equal(doubleClickTarget(targets).label, 'Maya')
})

test('a USD file loads what the pipeline loads first', () => {
  const loadTargets = { targets: [{ rel_path: 'asset.usda', label: 'Asset', primary: true }, { rel_path: 'geo.usd', label: 'geo', primary: false }] }
  const labels = importTargets({ project: 'P', rel: 'geo.usd', dccStatus: { Houdini: { connected: true } }, loadTargets }).map(t => t.label)
  assert.equal(labels[0], 'Houdini : Asset')
})
