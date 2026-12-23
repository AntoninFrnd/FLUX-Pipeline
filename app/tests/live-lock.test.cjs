const { test } = require('node:test')
const assert = require('node:assert/strict')
const { loadSrc } = require('./_ts_loader.cjs')

const { liveTraitsOfFiles, heldWarning } = loadSrc('lib/liveLock')
const en = (_fr, text) => text
const lock = { version: 'v005', by: 'alex', reason: 'approved' }

test('one entry per task: versions and formats of a task share it, other names give nothing', () => {
  const files = [
    'demo_char_utah_geo_model_main_v001.usd',
    'demo_char_utah_geo_model_main_v002.abc',
    'demo_sq010_sh0020_anim_body_main_v001.abc',
    'notes.txt',
  ]
  assert.deepEqual(liveTraitsOfFiles(files), [
    { step: 'geo', task: 'model', variant: 'main' },
    { step: 'anim', task: 'body', variant: 'main' },
  ])
})

test('a held publish names the new version, where live stays, who locked and why', () => {
  const said = 'v008 is published, live stays on v005, locked by alex: approved'
  assert.equal(heldWarning(en, { live_lock: lock, version_str: 'v008' }), said)
  assert.equal(heldWarning(en, { live_lock: lock, version: 8 }), said)
  assert.equal(heldWarning(en, { live_lock: lock, dest_path: 'x/v008/demo_char_utah_geo_model_main_v008.usd' }), said)
  assert.match(heldWarning(en, { live_lock: lock }), /^The new version is published, live stays on v005/)
})

test('no lock, no warning', () => {
  assert.equal(heldWarning(en, { live_lock: null, version_str: 'v008' }), null)
  assert.equal(heldWarning(en, []), null)
  assert.equal(heldWarning(en, null), null)
})
