const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const ts = require('typescript')

const mod = { exports: {} }
const js = ts.transpileModule(fs.readFileSync('app/src/lib/contracts.ts', 'utf8'), { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 } }).outputText
new Function('exports', 'module', 'require', js)(mod.exports, mod, () => ({}))
const { bareKind, splitKey, parentParam, makeRef, sameRef, refId, query, entityPath } = mod.exports

const ep = makeRef('Series', 'episode', 'EP01')
const sq = makeRef('Series', 'sequence', 'SQ010', ep)
const sh = makeRef('Series', 'shot', 'SH010', sq)
const asset = makeRef('Demo', 'asset', 'UTAH')

test('kinds: full key or bare, unknown throws', () => {
  assert.equal(bareKind('entity:shot'), 'shot')
  assert.equal(bareKind('asset'), 'asset')
  assert.throws(() => bareKind('entity:prop'))
  assert.deepEqual(splitKey('class:CHAR'), ['class', 'CHAR'])
  assert.deepEqual(splitKey('CHAR'), ['', 'CHAR'])
})
test('parent chain is root first, joined by "/" (wire.parent_ref)', () => {
  assert.equal(parentParam(sh), 'EP01/SQ010')
  assert.equal(parentParam(sq), 'EP01')
  assert.equal(parentParam(asset), '')
})
test('refs compare on the whole chain; SQ010 in EP01 != SQ010 in EP02', () => {
  const other = makeRef('Series', 'sequence', 'SQ010', makeRef('Series', 'episode', 'EP02'))
  assert.equal(sameRef(sq, makeRef('Series', 'sequence', 'SQ010', makeRef('Series', 'episode', 'EP01'))), true)
  assert.equal(sameRef(sq, other), false)
  assert.notEqual(refId(sq), refId(other))
  assert.equal(refId(sh), 'shot:EP01/SQ010/SH010')
})
test('entity paths match the routes', () => {
  assert.equal(entityPath(sh), '/shot/SH010?parent=EP01%2FSQ010')
  assert.equal(entityPath(asset, { step: 'GEO', instance: '', version: 'last' }), '/asset/UTAH?step=GEO&version=last')
  assert.equal(query({ a: '', b: null, c: undefined }), '')
})
