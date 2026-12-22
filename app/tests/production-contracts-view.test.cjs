const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const ts = require('typescript')

function load(file, deps = {}) {
  const mod = { exports: {} }
  const js = ts.transpileModule(fs.readFileSync(file, 'utf8'), { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 } }).outputText
  new Function('exports', 'module', 'require', js)(mod.exports, mod, name => deps[name] ?? {})
  return mod.exports
}

const contracts = load('app/src/lib/contracts.ts')
const view = load('app/src/pages/Production/contractView.ts', { '../../lib/contracts': contracts })
const { makeRef } = contracts
const { groupAssets, groupShots, taskSteps, taskStatus, providerName, description } = view

const ent = (ref, type = null, attributes = {}) => ({ ref, id: '', type, attributes })

test('assets grouped by class in profile order, no class last, names sorted', () => {
  const order = { CHAR: 1, PROP: 2 }
  const compare = (a, b) => (order[a] ?? 99) - (order[b] ?? 99) || a.localeCompare(b)
  const groups = groupAssets([
    ent(makeRef('P', 'asset', 'ROCK'), 'class:PROP'),
    ent(makeRef('P', 'asset', 'B10'), 'class:CHAR'),
    ent(makeRef('P', 'asset', 'B2'), 'class:CHAR'),
    ent(makeRef('P', 'asset', 'LOOSE')),
  ], compare)
  assert.deepEqual(groups.map(g => g.type), ['CHAR', 'PROP', ''])
  assert.deepEqual(groups[0].entities.map(e => e.ref.name), ['B2', 'B10'])
})

test('shots stay under their own sequence, SQ010 of EP01 != SQ010 of EP02', () => {
  const ep1 = makeRef('S', 'episode', 'EP01'), ep2 = makeRef('S', 'episode', 'EP02')
  const sq1 = makeRef('S', 'sequence', 'SQ010', ep1), sq2 = makeRef('S', 'sequence', 'SQ010', ep2)
  const empty = makeRef('S', 'sequence', 'SQ020', ep1)
  const orphanSeq = makeRef('S', 'sequence', 'SQ099')
  const groups = groupShots([ent(sq2), ent(sq1), ent(empty)], [
    ent(makeRef('S', 'shot', 'SH020', sq1)), ent(makeRef('S', 'shot', 'SH010', sq1)),
    ent(makeRef('S', 'shot', 'SH010', sq2)), ent(makeRef('S', 'shot', 'SH001', orphanSeq)),
  ])
  assert.deepEqual(groups.map(g => g.label), ['EP01/SQ010', 'EP01/SQ020', 'EP02/SQ010', 'SQ099'])
  assert.deepEqual(groups[0].shots.map(s => s.ref.name), ['SH010', 'SH020'])
  assert.equal(groups[1].shots.length, 0)
  assert.equal(groups[3].sequence, null)
})

test('task keys read bare, provider name and description', () => {
  const task = { steps: ['step:GEO', 'step:RIG'], status: 'status:WIP' }
  assert.deepEqual(taskSteps(task), ['GEO', 'RIG'])
  assert.equal(taskStatus(task), 'WIP')
  assert.equal(taskStatus({ ...task, status: null }), '')
  assert.equal(providerName({ providers: { entities: 'kitsu' } }), 'Kitsu')
  assert.equal(providerName({ providers: { entities: 'native' } }), 'FLUX')
  assert.equal(description(ent(makeRef('P', 'asset', 'A'), null, { description: 'hello' })), 'hello')
  assert.equal(description(ent(makeRef('P', 'asset', 'A'), null, { description: 3 })), '')
})

const home = load('app/src/pages/home/contractTasks.ts', { '../../lib/contracts': contracts })

test('home: open tasks first, then entity name (numeric) and order', () => {
  // The assignee filter is the backend's (flux_contracts.assignee_matches, ?assignee=).
  const t = (name, status = null, entity = 'A') => ({ entity: makeRef('P', 'asset', entity), name, steps: [], id: name, order: 0, status, assignees: [], attributes: {} })
  const sorted = home.sortContractTasks([t('a', 'status:DONE', 'A'), t('b', 'status:WIP', 'B'), t('c', null, 'A10'), t('d', null, 'A2')])
  assert.deepEqual(sorted.map(x => x.name), ['d', 'c', 'b', 'a'])
})
