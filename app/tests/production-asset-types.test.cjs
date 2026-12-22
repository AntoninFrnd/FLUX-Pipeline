const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const ts = require('typescript')

// Load a TS module, its relative imports through `deps`.
const load = (file, deps = {}) => {
  const mod = { exports: {} }
  const js = ts.transpileModule(fs.readFileSync(file, 'utf8'), { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 } }).outputText
  new Function('exports', 'module', 'require', js)(mod.exports, mod, name => deps[name])
  return mod.exports
}
const tracking = load('app/src/pages/Production/tracking.ts')
const { productionRowGroups, assetDisplayType } = load('app/src/pages/Production/tableRows.ts', { './tracking': tracking })
const { profileView } = load('app/src/lib/profile.ts')
// Type order as GET /profile serves it (backend/providers/native/profile.py).
const profile = profileView([['char', 0], ['env', 1], ['props', 2], ['fxrig', 3]].map(([value, order]) =>
  ({ key: `type:${value}`, domain: 'type', value, label: value, plural: value, icon: '', color: '', order })))
const asset = (id, type, order = 0) => ({ id, type, name: id, order, group_id: null, steps: [] })
const state = { sequences: [], shots: [], assets: [], asset_groups: [] }
const groups = rows => productionRowGroups(state, rows, 'asset', [], null, [], null, profile.compare('type'))

test('groups show in char, env, props order, other types after', () => {
  const r = groups([asset('p', 'props'), asset('x', 'vehicle'), asset('e', 'env'), asset('c', 'char')])
  assert.deepEqual(r.map(g => g.assetType), ['char', 'env', 'props', 'vehicle'])
})
test('fxrig assets show under char, their token untouched', () => {
  const r = groups([asset('fx', 'fxrig', 1), asset('hero', 'char', 0)])
  assert.deepEqual(r.map(g => g.assetType), ['char'])
  assert.deepEqual(r[0].entities.map(e => e.name), ['hero', 'fx'])
  assert.equal(r[0].entities[1].type, 'fxrig')
})
test('display type maps fxrig to char and leaves other tokens alone', () => {
  assert.equal(assetDisplayType('fxrig'), 'char')
  assert.equal(assetDisplayType('env'), 'env')
  assert.equal(assetDisplayType(''), '')
})
test('without a profile, groups sort alphabetically', () => {
  const r = productionRowGroups(state, [asset('p', 'props'), asset('c', 'char'), asset('e', 'env')], 'asset', [], null)
  assert.deepEqual(r.map(g => g.assetType), ['char', 'env', 'props'])
})
