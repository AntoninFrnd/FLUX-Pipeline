const { test } = require('node:test')
const assert = require('node:assert/strict')
const { loadSrc } = require('./_ts_loader.cjs')

const { softwareOfTask } = loadSrc('lib/taskSoftware')

test('the newest scene file of the task gives its software', () => {
  assert.equal(softwareOfTask('fx', ['a_v002.ma', 'a_v001.hipnc']), 'maya')
  assert.equal(softwareOfTask('anim', ['a_v002.usd', 'a_v001.HIP']), 'houdini')
})

test('without a scene file the step decides, Maya when nothing is known', () => {
  assert.equal(softwareOfTask('Lighting', ['a_v001.usd']), 'houdini')
  assert.equal(softwareOfTask('compositing', []), 'nuke')
  assert.equal(softwareOfTask('anim', []), 'maya')
})
