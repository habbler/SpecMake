// Run in a scratch directory with @specd/code-graph 0.1.0 and a Greenfield checkout.
import { createCodeGraphProvider } from '@specd/code-graph'
import { createHash } from 'node:crypto'
import { copyFileSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'

if (!process.argv[2]) throw Error('Supply the Greenfield checkout path')
const repo = resolve(process.argv[2])
const tmp = mkdtempSync(join(tmpdir(), 'ledger-'))
const root = join(tmp, 'project')
const read = path => readFileSync(path, 'utf8')
const edges = JSON.parse(read(join(repo, 'specmake-data/metadata/dependencies/trace.json')))
const documents = ['specifications/ledger.md', 'tests/abstract/examples.md']

async function specs() {
  return documents.flatMap(path => read(join(root, path)).split('\n## ').slice(1).map(section => {
    const [header, ...lines] = section.split('\n')
    const [specId, ...words] = header.split(' ')
    const title = words.join(' ')
    const spec = { specId, title, content: lines.join('\n'), path, description: title,
      workspace: 'ledger', dependsOn: edges[specId] ?? [] }
    const contentHash = createHash('sha256').update(JSON.stringify(spec)).digest('hex')
    return { spec: { ...spec, contentHash }, contentHash }
  }))
}

async function probe(store) {
  const graph = createCodeGraphProvider({ storagePath: join(tmp, store) })
  await graph.open()
  try {
    const result = await graph.index({ projectRoot: root, workspaces: [
      { name: 'ledger', codeRoot: root, specs }
    ] })
    if (result.errors.length) throw Error(JSON.stringify(result.errors))
    const [fn] = await graph.findSymbols({ name: 'can_import' })
    const impact = await graph.analyzeImpact(fn.id, 'upstream', 3)
    const parents = await graph.getSpecDependents('BR-01')
    console.log(store, result.filesIndexed, result.specsIndexed,
      parents.map(e => e.source).sort(), impact.affectedSymbols.map(s => s.name).sort())
  } finally {
    await graph.close()
  }
}

try {
  for (const dir of ['specifications', 'src', 'tests/abstract']) mkdirSync(join(root, dir), {recursive:true})
  for (const [label, path, before, after] of [
    ['wording', documents[0], 'Accept a journal entry', 'Accept a single journal entry'],
    ['code', 'src/ledger.py', 'sum(debits) == sum(credits)', 'abs(sum(debits) - sum(credits)) <= 1']
  ]) {
    for (const file of [...documents, 'src/ledger.py', 'tests/test_ledger.py'])
      copyFileSync(join(repo, file), join(root, file))
    await probe(label)
    await probe(label)
    const file = join(root, path)
    const original = read(file)
    if (!original.includes(before)) throw Error('Unexpected baseline in ' + path)
    writeFileSync(file, original.replace(before, after))
    await probe(label)
    await probe(label + '-fresh')
  }
} finally {
  rmSync(tmp, {recursive:true, force:true})
}
