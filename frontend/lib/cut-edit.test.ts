import test from 'node:test'
import assert from 'node:assert/strict'
import {defaultCut,toggleCut,cutEntry,type CutEdit} from './cut-edit'
test('cut requests have no generation duration, inferred language or speaker settings',()=>{
  const value=defaultCut('p');assert.equal(value.preset,'shorts');assert.equal(value.aspect,null)
  assert.ok(!('duration_seconds' in value));assert.ok(!('language' in value));assert.ok(!('speaker_count' in value))
  assert.equal(cutEntry({...value,source_id:'source'}).kind,'cut')
})
test('restore keeps persisted reasons and does not mutate the displayed edit',()=>{
  const edit={id:'e',version:3,removals:[{start:10,end:11,enabled:true,reason:'silence',evidence:'original evidence',uncertain:false,locked:false}]} as CutEdit
  const restored=toggleCut(edit,0);assert.equal(restored[0].enabled,false);assert.equal(restored[0].evidence,'original evidence')
  assert.equal(edit.removals[0].enabled,true);assert.throws(()=>toggleCut(edit,1))
})
