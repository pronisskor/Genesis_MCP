import test from 'node:test'
import assert from 'node:assert/strict'
import {defaultVideo} from './client'
import {builtinVideoCapabilities,rememberedVideoModel,videoFrameCount,videoFromImage,videoModels,selectedVideoModel,selectVideoModel,validVideoInputs,canContinueVideo,type VideoModel} from './video-models'
import {parseDuration,stepDuration} from './duration'
const model:VideoModel={id:'fixture-video',label:'Reference model',ready:true,reason:'',capabilities:{input_mode:'references',min_reference_images:1,max_reference_images:9,negative_prompt:false,samplers:['euler'],duration:{min:5,max:15,default:12},fps:24,frame_grid:{modulus:17,remainder:5},continuation:false,upscale:2}}
test('explicit provider selection adjusts supported settings without changing prompt or seed',()=>{
  const previous={...defaultVideo('p'),duration_seconds:2,sampler:'heun',prompt:'Keep scene',negative_prompt:'Keep negative',start_image_path:'start.png',end_image_path:'end.png',seed:200}
  const value=selectVideoModel(previous,model)
  assert.equal(value.model_id,'fixture-video');assert.equal(value.duration_seconds,12);assert.equal(value.fps,24);assert.equal(value.sampler,'euler');assert.equal(value.negative_prompt,'')
  assert.equal(value.prompt,previous.prompt);assert.equal(value.seed,200);assert.equal(value.start_image_path,null);assert.deepEqual(value.reference_image_paths,['start.png','end.png'])
  const returned=selectVideoModel(value,{id:'ltx-2.3',label:'LTX',ready:true,reason:'',capabilities:builtinVideoCapabilities});assert.equal(returned.start_image_path,'start.png');assert.equal(returned.end_image_path,null);assert.deepEqual(returned.resolution,previous.resolution)
  assert.equal(previous.start_image_path,'start.png');assert.equal(previous.sampler,'heun')
})
test('missing provider stays missing with exact saved values until explicit selection',()=>{
  const value={...defaultVideo('p'),model_id:'removed-provider',duration_seconds:12,reference_image_paths:['a.png']},before=structuredClone(value)
  assert.equal(selectedVideoModel(videoModels([],true),value),undefined);assert.equal(validVideoInputs(value,undefined),false);assert.deepEqual(value,before)
  assert.equal(videoModels(undefined,true)[0].id,'ltx-2.3')
})
test('parent-owned model drafts survive a composer remount and isolate projects',()=>{
  const cache=new Map(),ltx={id:'ltx-2.3',label:'LTX',ready:true,reason:'',capabilities:builtinVideoCapabilities}
  const first={...defaultVideo('first'),duration_seconds:2,negative_prompt:'First negative',sampler:'heun',start_image_path:'first.png',end_image_path:'last.png'}
  const reference=rememberedVideoModel(cache,first,model)
  // A newly mounted selector receives the same parent-owned map.
  const restored=rememberedVideoModel(cache,{...reference,duration_seconds:12},ltx)
  assert.equal(restored.negative_prompt,'First negative');assert.equal(restored.sampler,'heun');assert.equal(restored.duration_seconds,2);assert.equal(restored.end_image_path,'last.png')
  const second={...defaultVideo('second'),negative_prompt:'Second negative',start_image_path:'other.png'}
  const secondReference=rememberedVideoModel(cache,second,model)
  assert.deepEqual(secondReference.reference_image_paths,['other.png'])
  assert.equal(rememberedVideoModel(cache,secondReference,ltx).negative_prompt,'Second negative')
  assert.equal(rememberedVideoModel(cache,reference,ltx).negative_prompt,'First negative')
})
test('frame hint follows Python ties-to-even and then the provider grid',()=>{
  assert.equal(videoFrameCount(5.1875,model.capabilities),124);assert.equal(videoFrameCount(12,model.capabilities),294)
  assert.equal(videoFrameCount(5,model.capabilities),124);assert.equal(videoFrameCount(15,model.capabilities),362)
  assert.equal(videoFrameCount(5,builtinVideoCapabilities),null)
})
test('duration bounds and image input roles follow capabilities',()=>{
  assert.equal(parseDuration('12',5,15),12);assert.equal(parseDuration('4',5,15),null);assert.equal(parseDuration('12'),12);assert.equal(stepDuration(15,1,5,15),15)
  const value=selectVideoModel(defaultVideo('p'),model),reference=videoFromImage(value,'owned.png',model.capabilities)
  assert.equal(validVideoInputs(value,model.capabilities),false);assert.equal(validVideoInputs(reference,model.capabilities),true);assert.deepEqual(reference.reference_image_paths,['owned.png']);assert.equal(reference.start_image_path,null)
  assert.equal(validVideoInputs({...reference,reference_image_paths:Array(10).fill('owned.png')},model.capabilities),false)
  assert.equal(validVideoInputs({...reference,start_image_path:'wrong.png'},model.capabilities),false)
  const ltx=videoFromImage(defaultVideo('p'),'owned.png',builtinVideoCapabilities);assert.equal(ltx.start_image_path,'owned.png');assert.deepEqual(ltx.reference_image_paths,[])
})
test('legacy result continuation survives, unsupported provider results have no action',()=>{
  const result={metadata:{}} as Parameters<typeof canContinueVideo>[0]
  assert.equal(canContinueVideo(result),true);assert.equal(canContinueVideo({...result,metadata:{model_id:model.id,continuation_enabled:false}}),false)
})

test('existing MiniMax results can use H3 continuation even with the old capability flag',()=>{
  const result={id:'result',job_id:'job',path:'old.mp4',media_type:'video/mp4',size_bytes:1,
    sha256:'hash',created_at:'2026-11-04',metadata:{model_id:'minimax-h3',continuation_enabled:false}}
  assert.equal(canContinueVideo(result),true)
})

test('editable upscale is bounded and model switching restores its own draft',()=>{
  const adjustable:VideoModel={...model,capabilities:{...model.capabilities,upscale_range:{min:1,max:4,default:2,step:.05,alignment:32}}}
  const cache=new Map(),ltx={id:'ltx-2.3',label:'LTX',ready:true,reason:'',capabilities:builtinVideoCapabilities}
  const h3={...selectVideoModel(defaultVideo('p'),adjustable),reference_image_paths:['owned.png'],upscale_factor:1.5}
  assert.equal(validVideoInputs(h3,adjustable.capabilities),true)
  for(const scale of [0,.99,4.01,NaN,Infinity])assert.equal(validVideoInputs({...h3,upscale_factor:scale},adjustable.capabilities),false)
  const returned=rememberedVideoModel(cache,h3,ltx)
  assert.equal(returned.upscale_factor,2)
  assert.equal(rememberedVideoModel(cache,returned,adjustable).upscale_factor,1.5)
  assert.equal(validVideoInputs({...returned,upscale_factor:3},builtinVideoCapabilities),false)
})
