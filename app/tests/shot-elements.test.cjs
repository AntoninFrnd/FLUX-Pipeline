const { test } = require('node:test')
const assert = require('node:assert/strict')
const { loadSrc } = require('./_ts_loader.cjs')

const { findNodes, toggleElement } = loadSrc('lib/shotElements')
const { assetMessages } = loadSrc('lib/usdPublish')
const en = (_fr, text) => text

const cast = ['hero01', 'hero02', 'lamp01'].map(name => ({ name, asset: name.slice(0, 4), prim: `/assets/char/${name}` }))
const instances = { hero: [{ node: '|b', label: 'hero_02', instance: 2 }, { node: '|a', label: 'hero', instance: 1 }] }

test('each element of the shot gets the node with its number', () => {
  const found = findNodes(cast, instances).map(element => [element.name, element.node])
  assert.deepEqual(found, [['hero01', '|a'], ['hero02', '|b'], ['lamp01', '']])
})

test('an element without a node is published alone, from the selection', () => {
  const elements = findNodes(cast, instances)
  assert.deepEqual(toggleElement(elements, ['hero01'], 'hero02'), ['hero01', 'hero02'])
  assert.deepEqual(toggleElement(elements, ['hero01', 'hero02'], 'lamp01'), ['lamp01'])
  assert.deepEqual(toggleElement(elements, ['lamp01'], 'hero01'), ['hero01'])
  assert.deepEqual(toggleElement(elements, ['hero01'], 'hero01'), [])
})

test('messages name the shot when the publish is about a shot', () => {
  const component = { files: ['x'], waiting: ['a reason'], findings: [] }
  assert.deepEqual(assetMessages(en, component, true), ['The shot keeps its previous versions: a reason'])
  assert.deepEqual(assetMessages(en, component), ['The asset keeps its previous versions: a reason'])
})
