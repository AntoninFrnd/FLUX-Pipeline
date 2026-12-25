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
const tableRows = load('app/src/pages/Production/tableRows.ts', { './tracking': tracking })
const { assetTreeTypes, moveToGroup } = load('app/src/pages/Production/treeGroups.ts', { './tableRows': tableRows })

const byName = (a, b) => a.localeCompare(b)
const asset = (id, type, group_id = null) => ({ id, type, name: id, order: 0, group_id, steps: [] })
const group = (id, type) => ({ id, type, name: id, order: 0 })
const stateOf = (assets, asset_groups) => ({ sequences: [], shots: [], assets, asset_groups })
const names = items => items.map(item => item.name)

test('a new group shows at once, even in a type without any asset', () => {
  const types = assetTreeTypes(stateOf([asset('hero', 'char')], [group('cars', 'props')]), byName)
  assert.deepEqual(types.map(t => [t.type, t.count]), [['char', 1], ['props', 0]])
  assert.equal(types[1].groups[0].group.name, 'cars')
})

test('grouped assets leave the loose list, an unknown group keeps its asset visible', () => {
  const [chars] = assetTreeTypes(stateOf([asset('hero', 'char', 'mains'), asset('extra', 'char'), asset('lost', 'char', 'deleted')], [group('mains', 'char')]), byName)
  assert.deepEqual(names(chars.groups[0].assets), ['hero'])
  assert.deepEqual(names(chars.loose), ['extra', 'lost'])
})

test('an asset goes in a group and out again, never into another type', () => {
  const state = stateOf([asset('hero', 'char'), asset('lamp', 'props')], [group('mains', 'char')])
  const filed = moveToGroup(state, 'hero', 'char', 'mains')
  assert.equal(filed.assets[0].group_id, 'mains')
  assert.equal(moveToGroup(filed, 'hero', 'char', null).assets[0].group_id, null)
  assert.equal(moveToGroup(state, 'lamp', 'char', 'mains'), state)
})
