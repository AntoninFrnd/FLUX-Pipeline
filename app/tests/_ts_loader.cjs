// Shared TypeScript loader for the node:test suites: transpiles an app/src module and,
// recursively, its relative imports ('./x', '../../lib/x'). Bare imports go to require.
// Not a test file itself (test:js runs *.test.cjs only).
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')

const SRC = path.join(__dirname, '../src')
const cache = {}

function resolveFile(base) {
  for (const ext of ['.ts', '.tsx', '/index.ts']) {
    if (fs.existsSync(base + ext)) return base + ext
  }
  throw new Error(`cannot resolve ${base}`)
}

function loadFile(file) {
  if (cache[file]) return cache[file].exports
  const mod = { exports: {} }
  cache[file] = mod
  const compiled = ts.transpileModule(fs.readFileSync(file, 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020, jsx: ts.JsxEmit.ReactJSX },
  }).outputText
  const req = n => (n.startsWith('.') ? loadFile(resolveFile(path.resolve(path.dirname(file), n))) : require(n))
  new Function('exports', 'require', 'module', compiled)(mod.exports, req, mod)
  return mod.exports
}

/** Load app/src/<rel> (no extension), e.g. loadSrc('pages/Production/tracking'). */
const loadSrc = rel => loadFile(resolveFile(path.join(SRC, rel)))

module.exports = { loadSrc }
