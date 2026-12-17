import { test } from 'node:test'
import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { mkdtempSync, mkdirSync, readFileSync, writeFileSync, rmSync } from 'node:fs'
import path from 'node:path'
import { selectGenerationRuntime, validateGenerationRuntime } from './generation-runtime.ts'

const sha = (data: string | Buffer) => createHash('sha256').update(data).digest('hex')
function fixture() {
  const parent = path.resolve('workspace/verification/shared-generation-runtime/TASK-01/tmp')
  mkdirSync(parent, { recursive: true })
  const root = mkdtempSync(path.join(parent, 'runtime-'))
  const files = Object.fromEntries(['python.exe', 'python313.dll', 'python313.zip', 'python313._pth'].map(name => {
    writeFileSync(path.join(root, name), name)
    return [name, sha(name)]
  }))
  const inventory = Object.entries(files).map(([name, hash]) => `${hash}  ${name}\n`).join('')
  writeFileSync(path.join(root, 'FILES.sha256'), inventory)
  const manifest = { schema_version: 1, runtime_id: 'cp313-torch210-cu130-v1', python_version: '3.13.18',
    python_abi: 'cp313', platform: 'win_amd64', python_executable: 'python.exe', identity_files: files,
    inventory: { path: 'FILES.sha256', sha256: sha(inventory) } }
  const identity = path.join(root, 'generation-runtime.json')
  writeFileSync(identity, JSON.stringify(manifest))
  const config = path.join(root, 'startup.json')
  writeFileSync(config, JSON.stringify({ schema_version: 1, generation_runtime_root: '.', generation_runtime_sha256: sha(readFileSync(identity)) }))
  return { root, config, identity, manifest }
}

test('only explicit common settings select a verified runtime; absent config retains legacy', () => {
  const value = fixture()
  try {
    const runtime = selectGenerationRuntime(value.config, 'private-python')
    assert.equal(runtime.mode, 'common')
    assert.equal(runtime.python_executable, path.join(value.root, 'python.exe'))
    assert.equal(runtime.runtime_root, value.root)
    assert.deepEqual(selectGenerationRuntime(path.join(value.root, 'absent.json'), 'private-python'), {
      mode: 'legacy', python_executable: 'private-python', runtime_root: null, identity_path: null, identity_sha256: null,
    })
  } finally { rmSync(value.root, { recursive: true, force: true }) }
})

test('partial, empty, wrong-ID/ABI and tampered common configurations fail without fallback', () => {
  const value = fixture()
  try {
    for (const config of [{ generation_runtime_root: '.' }, { generation_runtime_sha256: 'a'.repeat(64) },
      { generation_runtime_root: '', generation_runtime_sha256: 'a'.repeat(64) }]) {
      writeFileSync(value.config, JSON.stringify({ schema_version: 1, ...config }))
      assert.throws(() => selectGenerationRuntime(value.config, 'private-python'))
    }
    for (const change of [{ runtime_id: 'wrong' }, { python_abi: 'cp312' }, { python_version: '3.13.17' },
      { identity_files: {} }, { python_executable: '../python.exe' }, { inventory: { path: '../FILES.sha256', sha256: 'a'.repeat(64) } }]) {
      writeFileSync(value.identity, JSON.stringify({ ...value.manifest, ...change }))
      assert.throws(() => validateGenerationRuntime(value.root, sha(readFileSync(value.identity))))
    }
    writeFileSync(value.identity, JSON.stringify(value.manifest))
    const pinned = sha(readFileSync(value.identity))
    writeFileSync(path.join(value.root, 'python313._pth'), 'changed')
    assert.throws(() => validateGenerationRuntime(value.root, pinned))
    writeFileSync(path.join(value.root, 'python313._pth'), 'python313._pth')
    writeFileSync(path.join(value.root, 'FILES.sha256'), 'changed')
    assert.throws(() => validateGenerationRuntime(value.root, pinned))
    assert.throws(() => validateGenerationRuntime(value.root, '0'.repeat(64)))
  } finally { rmSync(value.root, { recursive: true, force: true }) }
})
