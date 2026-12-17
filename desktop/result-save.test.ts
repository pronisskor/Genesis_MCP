import test from 'node:test'
import assert from 'node:assert/strict'
import {mkdtemp, readFile, readdir, rm, writeFile} from 'node:fs/promises'
import path from 'node:path'
import os from 'node:os'
import {defaultResultName, saveResultBytes} from './result-save.ts'

test('manual default uses the published basename and preserves legacy names', () => {
  const name = '여행_영상보간_004_20261012-090102.mp4'
  assert.equal(defaultResultName({path:`D:\\owned\\results\\${name}`, metadata:{result_name:name}}), name)
  assert.equal(defaultResultName({path:'/owned/Genesis_legacy.png', metadata:{}}), 'Genesis_legacy.png')
  assert.equal(defaultResultName({path:'/owned/legacy.png', metadata:{result_name:'../bad.png'}}), 'legacy.png')
})

test('manual save is same-name idempotent and preserves different existing files', async () => {
  const folder = await mkdtemp(path.join(os.tmpdir(), 'genesis-name-'))
  try {
    const destination = path.join(folder, '여행_이미지생성_001_20261012-090102.png')
    const bytes = Buffer.from('validated image')
    assert.equal(await saveResultBytes(destination, bytes), 'created')
    assert.equal(await saveResultBytes(destination, bytes), 'existing')
    assert.deepEqual(await readdir(folder), [path.basename(destination)])
    await writeFile(destination, 'user original')
    await assert.rejects(saveResultBytes(destination, bytes), /같은 이름의 다른 파일/)
    assert.equal(await readFile(destination, 'utf8'), 'user original')
    const chosen = path.join(folder, '사용자가 바꾼 이름.png')
    await saveResultBytes(chosen, bytes)
    assert.deepEqual(await readFile(chosen), bytes)
  } finally {
    assert.ok(path.resolve(folder).startsWith(path.resolve(os.tmpdir()) + path.sep))
    await rm(folder, {recursive:true, force:true})
  }
})

test('a partial write failure removes only its newly created file', async () => {
  const folder = await mkdtemp(path.join(os.tmpdir(), 'genesis-name-'))
  try {
    const original = path.join(folder, 'keep.png')
    const destination = path.join(folder, 'failed.png')
    await writeFile(original, 'user original')
    await assert.rejects(saveResultBytes(destination, Buffer.from('result'), async (handle) => {
      await handle.writeFile('partial')
      throw new Error('disk write failure')
    }), /disk write failure/)
    assert.deepEqual(await readdir(folder), ['keep.png'])
    assert.equal(await readFile(original, 'utf8'), 'user original')
  } finally {
    assert.ok(path.resolve(folder).startsWith(path.resolve(os.tmpdir()) + path.sep))
    await rm(folder, {recursive:true, force:true})
  }
})
