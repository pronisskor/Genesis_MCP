import { test } from 'node:test'
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdtempSync, mkdirSync, rmSync,existsSync,writeFileSync } from 'node:fs'
import path from 'node:path'
import { BackendProcess } from './backend-process.ts'

test('the desktop passes its packaged addon path to the real backend catalog', async () => {
  const python = process.env.GENESIS_PYTHON
  assert.ok(python, 'GENESIS_PYTHON must be explicit')
  const parent = path.resolve('workspace/verification/shared-generation-runtime/TASK-01/tmp')
  mkdirSync(parent, { recursive: true })
  const root = mkdtempSync(path.join(parent, 'catalog-'))
  const backend = new BackendProcess()
  const previous = process.env.GENESIS_VIDEO_ADDON_ROOT
  const previousRuntime = process.env.GENESIS_GENERATION_RUNTIME_CONTEXT
  delete process.env.GENESIS_VIDEO_ADDON_ROOT
  process.env.GENESIS_GENERATION_RUNTIME_CONTEXT = '{invalid inherited context'
  try {
    const addonRoot = path.join(root, 'addons')
    mkdirSync(addonRoot)
    writeFileSync(path.join(addonRoot, 'manifest.json'), JSON.stringify({ id: 'fixture-video', label: 'Fixture',
      entrypoint: 'provider.py', provider_api_version: 2, capabilities: {} }))
    writeFileSync(path.join(addonRoot, 'provider.py'),
      "import sys\ndef readiness(model_root, *, runtime):\n    return {'ready': True, 'reason': runtime.mode + '|' + runtime.python_executable + '|' + sys.executable}\n")
    const connection = await backend.start({ python, code: path.resolve('backend'), root,
      addonRoot })
    const response = await fetch(connection.baseUrl + '/video/models', { headers: { 'X-Genesis-Token': connection.token } })
    assert.equal(response.status, 200)
    const catalog = await response.json() as { id: string; reason: string }[]
    assert.deepEqual(catalog.map(model => model.id), ['ltx-2.3', 'fixture-video'])
    const [mode, selected, actual] = catalog[1].reason.split('|')
    assert.equal(mode, 'legacy')
    assert.equal(path.resolve(selected).toLowerCase(), path.resolve(python).toLowerCase())
    assert.equal(path.resolve(actual).toLowerCase(), path.resolve(python).toLowerCase())
  } finally {
    await backend.stop()
    if (previous === undefined) delete process.env.GENESIS_VIDEO_ADDON_ROOT
    else process.env.GENESIS_VIDEO_ADDON_ROOT = previous
    if (previousRuntime === undefined) delete process.env.GENESIS_GENERATION_RUNTIME_CONTEXT
    else process.env.GENESIS_GENERATION_RUNTIME_CONTEXT = previousRuntime
    rmSync(root, { recursive: true, force: true })
  }
})

test('a conflicting declared interpreter is refused before a backend can start', async () => {
  const backend = new BackendProcess()
  await assert.rejects(backend.start({ root: 'unused', code: 'unused', python: 'private-python', generationRuntime: {
    mode: 'common', python_executable: 'different-python', runtime_root: 'runtime', identity_path: 'identity', identity_sha256: 'a'.repeat(64),
  } }), /interpreter/)
})

test('stopping Genesis leaves an independent Python process running', async () => {
  const python = process.env.GENESIS_PYTHON
  assert.ok(python, 'GENESIS_PYTHON must be explicit')
  const parent = path.resolve('workspace/verification/shared-generation-runtime/TASK-01/tmp')
  mkdirSync(parent, { recursive: true })
  const root = mkdtempSync(path.join(parent, 'process-'))
  const unrelated = spawn(python, ['-c', 'import time; time.sleep(120)'], { windowsHide: true, stdio: 'ignore' })
  const backend = new BackendProcess()
  try {
    const cut=path.join(root,'absent-cut')
    const connection = await backend.start({ python, code: path.resolve('backend'), root: path.join(root, 'data'),cut:{runtime:cut,models:path.join(cut,'models'),cuda:path.join(cut,'cuda'),ffmpeg:path.join(cut,'ffmpeg.exe')} })
    assert.equal((await fetch(connection.baseUrl + '/health')).status, 401)
    assert.equal((await fetch(connection.baseUrl + '/health', { headers: { 'X-Genesis-Token': connection.token } })).status, 200)
    assert.equal(existsSync(cut),false,'startup/health do not acquire cut assets')
    await backend.stop()
    await assert.rejects(fetch(connection.baseUrl + '/health'))
    assert.equal(unrelated.exitCode, null)
    assert.equal(unrelated.killed, false)
  } finally {
    await backend.stop()
    const exited = new Promise<void>(resolve => unrelated.once('exit', () => resolve()))
    unrelated.kill()
    await exited
    rmSync(root, { recursive: true, force: true })
  }
})
