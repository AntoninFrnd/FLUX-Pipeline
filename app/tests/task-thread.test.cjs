const { test } = require('node:test')
const assert = require('node:assert/strict')
const { loadSrc } = require('./_ts_loader.cjs')

const { taskThread } = loadSrc('pages/Production/threadParts')
const publish = (file, time, description) => ({ id: file, user: 'TOM', file, dest_folder: '', date: '2026-12-01', time, description })
const comment = (id, time, version) => ({ id, text: id, author: 'LEA', date: '2026-12-01', time, version })
const shape = parts => parts.map(({ published, comments }) => [published?.version ?? '', published?.text ?? '', comments.map(c => c.id).join()])

test('the retakes stand under the version they are about, everything oldest first', () => {
  const publishes = [publish('a_v002.usd', '12:00', 'fixed'), publish('a_v001.abc', '10:01', ''), publish('a_v001.usd', '10:02', 'first pass')]
  const comments = [comment('late', '13:00', 'v001'), comment('second', '12:30', 'v002'), comment('early', '10:30', 'v001')]
  assert.deepEqual(shape(taskThread(publishes, comments)), [
    ['v001', 'first pass', 'early,late'],
    ['v002', 'fixed', 'second'],
  ])
})

test('a message without version goes under the version of its time, or before all of them', () => {
  const comments = [comment('idea', '09:00'), comment('after', '11:00')]
  assert.deepEqual(shape(taskThread([publish('a_v001.usd', '10:00', '')], comments)), [['', '', 'idea'], ['v001', '', 'after']])
})
