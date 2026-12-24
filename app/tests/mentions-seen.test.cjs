const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const ts = require('typescript')

const js = ts.transpileModule(fs.readFileSync('app/src/hooks/useMentions.ts', 'utf8'),
  { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 } }).outputText

// Run the hook once with its effect, and tell what it wrote and announced.
async function showMentions({ onScreen, unread, refused = false }) {
  const calls = []
  const stubs = {
    react: { useEffect: effect => effect() },
    './useFeeds': { useMentionsFeed: () => ({ unreadMentions: unread }) },
    '../api/client': { api: { markMentionsRead: async () => {
      calls.push('mark')
      if (refused) throw new Error('refused')
    } } },
  }
  global.window = { dispatchEvent: event => calls.push(event.type) }
  const mod = { exports: {} }
  new Function('exports', 'require', 'module', js)(mod.exports, name => stubs[name], mod)
  mod.exports.useMarkMentionsSeen(onScreen)
  await new Promise(setImmediate)
  delete global.window
  return calls
}

test('mentions on screen are marked read, then the badge is told', async () => {
  assert.deepEqual(await showMentions({ onScreen: true, unread: 3 }), ['mark', 'flux:mentions'])
})
test('nothing is written while they are hidden or already read', async () => {
  assert.deepEqual(await showMentions({ onScreen: false, unread: 3 }), [])
  assert.deepEqual(await showMentions({ onScreen: true, unread: 0 }), [])
})
test('a refused write announces nothing and raises nothing', async () => {
  assert.deepEqual(await showMentions({ onScreen: true, unread: 3, refused: true }), ['mark'])
})
