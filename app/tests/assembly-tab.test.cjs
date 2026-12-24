const { test } = require('node:test')
const assert = require('node:assert/strict')
const { loadSrc } = require('./_ts_loader.cjs')

const { stateWord, problemText, sourceText, assetsText, entityOfAddress, STATE_COLOR } = loadSrc('pages/usd/assemblyText')
const en = (_fr, text) => text

test('every state has a word and a colour', () => {
  for (const state of ['current', 'outdated', 'pinned', 'chosen', 'missing', 'unused']) {
    assert.equal(stateWord(en, state), state)
    assert.match(STATE_COLOR[state], /^var\(--/)
  }
})

test('a problem is said in words, with what it is about', () => {
  const said = (code, message, where = '') => problemText(en, { code, message, where })
  assert.equal(said('notAssembled', 'the shot is not assembled yet'), 'Not assembled yet.')
  assert.equal(said('notAssembled', 'left out', 'lamp01'), 'lamp01 : left out, its asset has no USD yet')
  assert.equal(said('rigPoints', 'body: 3 points, 4 expected'), 'body: 3 points, 4 expected')
})

test('a line says where it comes from, and a shot what it holds', () => {
  const line = { step: 'anim', task: 'polish', variant: 'main', is_shared: false }
  assert.equal(sourceText(en, line), 'polish · main')
  assert.equal(sourceText(en, { ...line, is_shared: true }), 'shared by the sequence')
  assert.equal(sourceText(en, { ...line, step: '', task: '' }), 'set dressing')
  assert.equal(assetsText({ hero: 1, lamp: 2 }), 'hero, lamp x2')
})

test('the own address of the tab names an asset or a shot with its parents', () => {
  const shot = entityOfAddress('?project=Demo&kind=shot&name=0010&parent=EP01/010')
  assert.equal(shot.kind, 'entity:shot')
  assert.equal(shot.parent.kind, 'entity:sequence')
  assert.equal(shot.parent.parent.name, 'EP01')
  assert.equal(entityOfAddress('?project=Demo&kind=asset&name=hero').parent, null)
  assert.equal(entityOfAddress('?project=Demo&kind=sequence&name=010'), null)
  assert.equal(entityOfAddress('?kind=asset&name=hero'), null)
})
