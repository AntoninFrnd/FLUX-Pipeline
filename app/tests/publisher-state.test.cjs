const { test } = require('node:test')
const assert = require('node:assert/strict')
const { loadSrc } = require('./_ts_loader.cjs')

const { pickProject } = loadSrc('ProjectContext')
const { publishedMessage } = loadSrc('pages/publisher/publishedMessage')
const en = (_fr, text) => text

test('the backend project wins, then the last one used here, then the first of the list', () => {
  assert.equal(pickProject('b', 'c', ['a', 'b', 'c']), 'b')
  assert.equal(pickProject('gone', 'c', ['a', 'b', 'c']), 'c')
  assert.equal(pickProject('gone', 'gone', ['a', 'b']), 'a')
})

test('a list that could not be read keeps the known project', () => {
  assert.equal(pickProject('', 'c', null), 'c')
  assert.equal(pickProject('', '', null), '')
})

test('an artist who is on no project opens none, even one used here before', () => {
  assert.equal(pickProject('', 'c', []), '')
})

test('a publish toast names the file, its version and its format', () => {
  assert.equal(publishedMessage(en, 'demo_char_hero', '.abc', 'v002'), 'Published: demo_char_hero v002 (.abc)')
  assert.equal(publishedMessage(en, 'demo_char_hero', '.abc', '002'), 'Published: demo_char_hero v002 (.abc)')
  assert.equal(publishedMessage(en, 'demo_char_hero', '.png'), 'Published: demo_char_hero (.png)')
  assert.equal(publishedMessage(en, 'demo_char_hero_geo_modeling_main', '.ma', 'v001'),
    'Published: char_hero_geo_modeling_main v001 (.ma)')
})
