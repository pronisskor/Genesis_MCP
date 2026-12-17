import { test } from 'node:test'
import assert from 'node:assert/strict'
import { mkdtempSync, mkdirSync, writeFileSync } from 'node:fs'
import path from 'node:path'
import { installedLaunchRoots, installedModelRoot, privatePython } from './installation.ts'

test('direct packaged launch resolves addon and isolated data beside its startup configuration', () => {
  const parent = path.resolve('workspace/verification/h3-direct-launch/tmp')
  mkdirSync(parent, { recursive: true })
  const folder = mkdtempSync(path.join(parent, 'direct-'))
  const config = path.join(folder, 'startup.json')
  writeFileSync(config, JSON.stringify({ schema_version: 1, data_root: '../development data', video_addon_root: '../video addons' }))
  assert.deepEqual(installedLaunchRoots(config, 'ordinary-data', {}), {
    root: path.resolve(folder, '../development data'), addonRoot: path.resolve(folder, '../video addons'),
  })
})

test('ordinary packages retain their data root and have no implicit video addon', () => {
  assert.deepEqual(installedLaunchRoots(path.resolve('workspace/verification/h3-direct-launch/absent.json'), 'ordinary-data', {}),
    { root: 'ordinary-data', addonRoot: undefined })
})

test('explicit launch paths override package configuration and an empty addon disables it', () => {
  const parent = path.resolve('workspace/verification/h3-direct-launch/tmp')
  mkdirSync(parent, { recursive: true })
  const folder = mkdtempSync(path.join(parent, 'override-'))
  const config = path.join(folder, 'startup.json')
  writeFileSync(config, JSON.stringify({ schema_version: 1, data_root: '../development data', video_addon_root: '../video addons' }))
  assert.deepEqual(installedLaunchRoots(config, 'ordinary-data', { GENESIS_DATA_ROOT: 'explicit-data', GENESIS_VIDEO_ADDON_ROOT: 'explicit-addon' }),
    { root: 'explicit-data', addonRoot: 'explicit-addon' })
  assert.deepEqual(installedLaunchRoots(config, 'ordinary-data', { GENESIS_VIDEO_ADDON_ROOT: '' }),
    { root: path.resolve(folder, '../development data'), addonRoot: undefined })
})

test('installation model location is independent of user settings and working directory', () => {
  const evidence = path.resolve('workspace/verification/cut-edit/live/tmp')
  mkdirSync(evidence, { recursive: true })
  const folder = mkdtempSync(path.join(evidence, 'installation-'))
  const config = path.join(folder, 'installation.json')
  writeFileSync(config, JSON.stringify({ schema_version: 1, model_root: '../model store' }))
  const oldCwd = process.cwd()
  try {
    process.chdir(folder)
    assert.equal(installedModelRoot(config, 'unrelated-data'), path.resolve(folder, '../model store'))
  } finally { process.chdir(oldCwd) }
  assert.equal(installedModelRoot(path.join(folder, 'absent.json'), folder), path.join(folder, 'models'))
})

test('both development and release select their private interpreter', () => {
  const previous = process.env.GENESIS_PYTHON
  process.env.GENESIS_PYTHON = 'unrelated-python.exe'
  try {
    assert.equal(privatePython('app', 'resources', false), path.join('app', 'build', 'genesis-runtime', 'python.exe'))
    assert.equal(privatePython('app', 'resources', true), path.join('resources', 'runtime', 'python.exe'))
  } finally {
    if (previous === undefined) delete process.env.GENESIS_PYTHON
    else process.env.GENESIS_PYTHON = previous
  }
})
