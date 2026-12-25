const { test } = require('node:test')
const assert = require('node:assert/strict')
const { loadSrc } = require('./_ts_loader.cjs')

const { tableColumns } = loadSrc('pages/Production/trackingColumns')
const shown = (room, departments, timed) => {
  const { timing, casting } = tableColumns(room, departments, timed)
  return [timing, casting].join()
}

test('the departments keep their room: casting leaves first, then timing', () => {
  assert.equal(shown(954, 6, true), 'true,true')
  assert.equal(shown(800, 6, true), 'true,false')
  assert.equal(shown(700, 6, true), 'false,false')
  assert.equal(shown(null, 6, true), 'true,true')
})

test('the assets have no timing', () => {
  assert.equal(shown(800, 6, false), 'false,true')
})

test('six departments fit without scrolling in a narrow window', () => {
  assert.ok(tableColumns(560, 6, true).minWidth <= 560)
})
