const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const ts = require('typescript')

const mod = { exports: {} }
const js = ts.transpileModule(fs.readFileSync('app/src/lib/profile.ts', 'utf8'), { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 } }).outputText
new Function('exports', 'module', 'require', js)(mod.exports, mod, () => ({}))
const { profileView, EMPTY_PROFILE, FALLBACK_COLOR, UNKNOWN_ORDER } = mod.exports

const entry = (key, label, extra = {}) => {
  const [domain, value] = key.split(':')
  return { key, domain, value, label, plural: '', icon: '', color: '', order: 0, ...extra }
}
const profile = profileView([
  entry('type:char', 'Chara', { color: 'var(--prod-chara)', order: 0 }),
  entry('type:fxrig', 'FX Rig', { plural: 'FX Rigs', color: 'var(--prod-fx)', order: 3 }),
  entry('type:set', 'Set', { order: 4 }),
  entry('status:WIP', 'En cours'),
  entry('entity:shot', 'Shot', { plural: 'Shots' }),
])

test('labels, plurals and colors come from the entries', () => {
  assert.equal(profile.label('status', 'WIP'), 'En cours')
  assert.equal(profile.plural('type', 'fxrig'), 'FX Rigs')
  assert.equal(profile.plural('type', 'char'), 'Chara')   // no plural: label
  assert.equal(profile.color('type', 'char'), 'var(--prod-chara)')
  assert.equal(profile.color('type', 'set'), FALLBACK_COLOR)   // empty color: fallback
})
test('token values match as they are (D61), statuses in upper case, entity kinds in lower case', () => {
  assert.equal(profile.label('type', 'fxrig'), 'FX Rig')
  assert.equal(profile.label('type', 'FXRIG'), 'FXRIG')
  assert.equal(profile.label('status', 'wip'), 'En cours')
  assert.equal(profile.plural('entity', 'SHOT'), 'Shots')
})
test('unknown keys show their value, sort last, then by value', () => {
  assert.equal(profile.label('type', 'vehicle'), 'vehicle')
  assert.equal(profile.order('type', 'vehicle'), UNKNOWN_ORDER)
  assert.deepEqual(['vehicle', 'set', 'boat', 'char'].sort(profile.compare('type')), ['char', 'set', 'boat', 'vehicle'])
})
test('the empty profile is the fallback', () => {
  assert.equal(EMPTY_PROFILE.loaded, false)
  assert.equal(profile.loaded, true)
  assert.equal(EMPTY_PROFILE.label('status', 'WIP'), 'WIP')
  assert.equal(EMPTY_PROFILE.color('type', 'char'), FALLBACK_COLOR)
})
