import test from 'node:test'
import assert from 'node:assert/strict'
import {mkdtemp, mkdir, readFile, realpath, rename, symlink, writeFile} from 'node:fs/promises'
import os from 'node:os'
import path from 'node:path'
import {ownedH3Reference} from './h3-reference-file.ts'

test('H3 photo lookup is read-only, independent of result count, and follows atomic updates', async () => {
  const root = await mkdtemp(path.join(os.tmpdir(), 'minigene-photo-'))
  const folder = path.join(root, 'projects', 'A'), inputs = path.join(folder, 'inputs')
  await mkdir(inputs, {recursive: true})
  const photo = path.join(inputs, 'owned.png'), manifest = path.join(folder, 'project.json')
  await writeFile(photo, 'fixture image bytes')
  const data = {id: 'A', inputs: [photo], input_metadata: {[photo]: {name: '원본 사진.png'}},
    results: Array.from({length: 10000}, (_, i) => ({id: String(i), path: 'Z:/offline/result.mp4', metadata: {prompt: 'x'.repeat(500)}}))}
  await writeFile(manifest, JSON.stringify(data))
  const before = await readFile(manifest)
  assert.deepEqual(await ownedH3Reference(root, 'A', 0), {path: await realpath(photo), name: '원본 사진.png', size: 19})
  assert.deepEqual(await readFile(manifest), before)
  assert.equal(await readFile(photo, 'utf8'), 'fixture image bytes')
  data.input_metadata[photo].name = '새 이름.png'
  await writeFile(manifest + '.tmp', JSON.stringify(data)); await rename(manifest + '.tmp', manifest)
  assert.equal((await ownedH3Reference(root, 'A', 0)).name, '새 이름.png')
})

test('H3 photo lookup rejects cross-project paths, mismatched identity, traversal, and links', async () => {
  const root = await mkdtemp(path.join(os.tmpdir(), 'minigene-photo-safety-'))
  for (const id of ['A','B']) await mkdir(path.join(root,'projects',id,'inputs'), {recursive:true})
  const photo = path.join(root,'projects','B','inputs','other.png')
  await writeFile(photo, 'other project original')
  const manifest = path.join(root,'projects','A','project.json')
  await writeFile(manifest, JSON.stringify({id:'A',inputs:[photo]}))
  await assert.rejects(ownedH3Reference(root,'A',0), /invalid/)
  await assert.rejects(ownedH3Reference(root,'../B',0), /invalid/)
  await assert.rejects(ownedH3Reference(root,'A',-1), /invalid/)
  await assert.rejects(ownedH3Reference(root,'A',0.5), /invalid/)
  await writeFile(manifest, JSON.stringify({id:'B',inputs:[photo]}))
  await assert.rejects(ownedH3Reference(root,'A',0), /invalid/)
  await symlink(path.join(root,'projects','B'),path.join(root,'projects','linked'),'junction')
  await assert.rejects(ownedH3Reference(root,'linked',0), /invalid/)
  assert.equal(await readFile(photo,'utf8'),'other project original')
})
