const { test } = require('node:test')
const assert = require('node:assert/strict')
const { loadSrc } = require('./_ts_loader.cjs')

const { folderDrop } = loadSrc('lib/folderDrop')
const none = { type: '', name: '', ep: '', seq: '', shot: '', step: '', task: '', variant: '' }
const hero = { ...none, type: 'char', name: 'hero' }
const drop = (path, tokens) => folderDrop('demo', path.split('/'), tokens)

test('a file dropped on an asset, a shot or one of their steps is published there', () => {
  const asset = drop('assets/char/hero/geo', { ...hero, step: 'geo' })
  assert.equal(asset.kind, 'publish')
  assert.deepEqual(asset.prefill.sel, { type: 'char', name: 'hero', step: 'geo', task: '', variant: '' })
  const shot = drop('shots/ep01/010/0040', { ...none, ep: 'ep01', seq: '010', shot: '0040' })
  assert.deepEqual([shot.kind, shot.prefill.mode, shot.prefill.sel.shot], ['publish', 'shot', '0040'])
})

test('a scene dropped on a work folder becomes its next version', () => {
  assert.deepEqual(drop('assets/char/hero/work/maya/rig', hero),
    { kind: 'work', step: 'rig', entity: 'asset', type: 'char', name: 'hero' })
})

test('any other folder receives a copy', () => {
  assert.equal(drop('assets/char/hero/geo/geo/ref', { ...hero, step: 'geo', task: 'geo', variant: 'ref' }).kind, 'copy')
  assert.equal(drop('assets/char', { ...none, type: 'char' }).kind, 'copy')
  assert.equal(drop('library/hdri', none).kind, 'copy')
})
