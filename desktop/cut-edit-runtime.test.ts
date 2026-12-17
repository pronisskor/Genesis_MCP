import {test} from 'node:test'
import assert from 'node:assert/strict'
import path from 'node:path'
import {cutRuntimePaths} from './cut-edit-runtime.ts'
test('cut assets resolve beside the app independently of the generation interpreter',()=>{
 assert.deepEqual(cutRuntimePaths('app','resources',false),{runtime:path.join('app','build','cut-edit-runtime'),models:path.join('app','build','cut-edit-runtime','models'),cuda:path.join('app','build','cut-edit-tools','cuda'),ffmpeg:path.join('app','build','cut-edit-tools','ffmpeg.exe')})
 assert.equal(cutRuntimePaths('app','resources',true).runtime,path.join('resources','cut-edit-runtime'))
 assert.equal(cutRuntimePaths('app','resources',true).cuda,path.join('resources','cut-edit-tools','cuda'))
})
