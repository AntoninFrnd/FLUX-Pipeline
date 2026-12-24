const { test } = require('node:test')
const assert = require('node:assert/strict')
const { loadSrc } = require('./_ts_loader.cjs')

const { stateWord, waitingText, entityOfAddress, STATE_COLOR } = loadSrc('pages/usd/assemblyText')
const en = (_fr, text) => text

test('every state has a word and a colour', () => {
  for (const state of ['current', 'outdated', 'pinned', 'missing']) {
    assert.equal(stateWord(en, state), state)
    assert.match(STATE_COLOR[state], /^var\(--/)
  }
})

test('waiting lines read without their code', () => {
  assert.equal(waitingText(en, 'notAssembled: the shot is not assembled yet'), 'Not assembled yet.')
  assert.equal(waitingText(en, 'rigPoints: body: 3 points, 4 expected'), 'body: 3 points, 4 expected')
  assert.equal(waitingText(en, 'held'), 'held')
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
