const { test } = require('node:test')
const assert = require('node:assert/strict')
const { loadSrc } = require('./_ts_loader.cjs')

const { assetMessages } = loadSrc('lib/usdPublish')
const en = (_fr, text) => text
const finding = (level, message) => ({ level, code: 'x', where: 'hero', message })

test('a look before the model says that no asset is written', () => {
  const component = { files: [], waiting: [], findings: [finding('warning', 'no model is published yet')] }
  assert.deepEqual(assetMessages(en, component), ['The asset is not assembled: no model is published yet'])
})

test('an asset that waits says why once, then its warnings', () => {
  const component = {
    files: ['hero.usda'], waiting: ['topology: a part moved'],
    findings: [finding('blocking', 'a part moved'), finding('warning', 'not compared')],
  }
  assert.deepEqual(assetMessages(en, component),
    ['The asset keeps its previous versions: topology: a part moved', 'Asset : not compared'])
})

test('nothing to say about an asset that followed, or that did not change', () => {
  assert.deepEqual(assetMessages(en, { files: ['hero.usda'], waiting: [], findings: [] }), [])
  assert.deepEqual(assetMessages(en, null), [])
})
