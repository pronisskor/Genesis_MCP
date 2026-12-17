import { test } from 'node:test'
import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { EventEmitter } from 'node:events'
import { createRequire } from 'node:module'
import { mkdtempSync, mkdirSync, writeFileSync, readFileSync, rmSync } from 'node:fs'
import path from 'node:path'

const require = createRequire(import.meta.url)
const { Module } = require('node:module')
const { buildSync } = require('esbuild')
const sha = (value: string | Buffer) => createHash('sha256').update(value).digest('hex')

test('updater inspection and detached helper use the selected common interpreter while helper pinning remains enforced', async () => {
  const parent = path.resolve('workspace/verification/shared-generation-runtime/TASK-01/tmp')
  mkdirSync(parent, { recursive: true })
  const root = mkdtempSync(path.join(parent, 'updater-'))
  const resourcesDescriptor = Object.getOwnPropertyDescriptor(process, 'resourcesPath')
  try {
    const target = path.join(root, 'install'), runtime = path.join(root, 'common'), resources = path.join(target, 'resources')
    mkdirSync(runtime, { recursive: true }); mkdirSync(path.join(resources, 'updater'), { recursive: true })
    Object.defineProperty(process, 'resourcesPath', { configurable: true, value: resources })
    const identities = Object.fromEntries(['python.exe', 'python313.dll', 'python313.zip', 'python313._pth'].map(name => {
      writeFileSync(path.join(runtime, name), name); return [name, sha(name)]
    }))
    writeFileSync(path.join(runtime, 'FILES.sha256'), 'inventory fixture')
    const identity = path.join(runtime, 'generation-runtime.json')
    writeFileSync(identity, JSON.stringify({ schema_version: 1, runtime_id: 'cp313-torch210-cu130-v1',
      python_version: '3.13.18', python_abi: 'cp313', platform: 'win_amd64', python_executable: 'python.exe',
      identity_files: identities, inventory: { path: 'FILES.sha256', sha256: sha('inventory fixture') } }))
    const startup = path.join(target, 'startup.json')
    writeFileSync(startup, JSON.stringify({ schema_version: 1, generation_runtime_root: '../common', generation_runtime_sha256: sha(readFileSync(identity)) }))
    const script = path.join(resources, 'updater', 'updater.py')
    writeFileSync(script, '# updater fixture bytes\n')
    const scriptHash = sha(readFileSync(script))
    const cache = path.join(root, 'cache'), helperRelative = `helpers/helper-${scriptHash}-${'a'.repeat(32)}.py`
    mkdirSync(path.join(cache, 'helpers'), { recursive: true })
    writeFileSync(path.join(cache, helperRelative), readFileSync(script))
    const spawned: { command: string; args: string[]; options: { env: NodeJS.ProcessEnv; detached?: boolean } }[] = []
    let reply = { action: 'helper', helper: helperRelative }
    const compiled = buildSync({ entryPoints: ['desktop/github-updater.ts'], bundle: true, platform: 'node', format: 'cjs',
      external: ['electron'], write: false }).outputFiles[0].text
    const loaded = new Module(path.join(root, 'updater.cjs'))
    loaded.filename = path.join(root, 'updater.cjs'); loaded.paths = require.resolve.paths('esbuild')
    loaded.require = (name: string) => name === 'electron' ? {
      app: { isPackaged: true, getVersion: () => '0.1.8', getPath: (key: string) => key === 'exe' ? path.join(target, 'Genesis.exe') : root },
      BrowserWindow: class {}, ipcMain: {},
    } : name === 'node:child_process' ? {
      spawn(command: string, args: string[], options: { env: NodeJS.ProcessEnv; detached?: boolean }) {
        spawned.push({ command, args, options })
        const child = Object.assign(new EventEmitter(), { stdout: new EventEmitter(), unref() {} })
        queueMicrotask(() => {
          child.emit('spawn')
          if (args.includes('inspect')) { child.stdout.emit('data', JSON.stringify(reply)); child.emit('close', 0) }
        })
        return child
      },
    } : require(name)
    loaded._compile(compiled, loaded.filename)
    const context = { ...loaded.exports.updateContext(), cache }
    assert.equal(context.python, path.join(runtime, 'python.exe'))
    assert.equal(await loaded.exports.applyBeforeStartup(context), 'exit')
    assert.equal(spawned.length, 2)
    assert.ok(spawned.every(item => item.command === context.python))
    assert.equal(spawned[1].options.detached, true)
    assert.equal(spawned[1].options.env.GENESIS_SESSION_TOKEN, undefined)
    assert.equal(sha(readFileSync(script)), scriptHash)
    // An unpinned helper must never be launched, even with a correct common runtime.
    reply = { action: 'helper', helper: 'helpers/untrusted.py' }
    assert.equal(await loaded.exports.applyBeforeStartup(context), 'continue')
    assert.equal(spawned.length, 3)
    writeFileSync(path.join(runtime, 'python313._pth'), 'changed')
    assert.throws(() => loaded.exports.updateContext())
    await assert.rejects(loaded.exports.applyBeforeStartup(context))
    assert.equal(spawned.length, 3)
  } finally {
    if (resourcesDescriptor) Object.defineProperty(process, 'resourcesPath', resourcesDescriptor)
    else delete (process as NodeJS.Process & { resourcesPath?: string }).resourcesPath
    rmSync(root, { recursive: true, force: true })
  }
})
