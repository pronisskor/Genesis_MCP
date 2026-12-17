import type {ReferenceSelection} from '../components/ReferencePicker'
import {GenerateButton} from '../components/GenerateButton'
import { t } from '../lib/i18n'
import { useState } from 'react'
import { Sparkles } from 'lucide-react'
import { type ProjectRecord, type VideoRequest, type VideoContinuationRequest, type ResultRecord, type JobSnapshot, type QueueRecord } from '../lib/client'
import {useVideoResolution} from '../lib/use-video-resolution'
import {selectedVideoModel,validVideoInputs,type VideoModel,type VideoDraftCache} from '../lib/video-models'
import { VideoComposer } from '../components/VideoComposer'
import { VideoSettingsControls } from '../components/VideoSettingsControls'
import { AdvancedVideoSettings } from '../components/AdvancedVideoSettings'
import { ResultGallery } from '../components/ResultGallery'
import { GenerationProgress } from '../components/GenerationProgress'
import { H3GenerationProgress } from '../components/H3GenerationProgress'
import { ComposerSplit } from '../components/WorkspacePanes'
import {ContinueVideoDialog} from '../components/ContinueVideoDialog'
import {H3ContinuationDialog} from '../components/H3ContinuationDialog'

export function VideoGeneration({queueCount=0,models,draftCache,onImport,modelReady,project,value,active,job,h3Queue,onChange,onImage,onGenerate,onGenerateQueue,onCancel,onProject,onContinue,selectedSourceId,onSelectSource,advancedOpen,onAdvancedOpen,onReferenceSelection}:{queueCount?:number;models:VideoModel[];draftCache:VideoDraftCache;onImport:(files?:File[])=>Promise<string[]>;modelReady:boolean;project:ProjectRecord;value:VideoRequest;active:boolean;job:JobSnapshot|null;h3Queue?:QueueRecord|null;onChange:(value:VideoRequest)=>void;onImage:(slot:'start'|'end',file?:File)=>Promise<void>;onGenerate:()=>void;onGenerateQueue?:()=>void;onCancel:()=>void;onProject:(p:ProjectRecord)=>void;onContinue:(request:VideoContinuationRequest)=>Promise<boolean>;selectedSourceId?:string;onSelectSource:(result:ResultRecord)=>void;advancedOpen?:boolean;onAdvancedOpen?:(open:boolean)=>void;onReferenceSelection?:(value:ReferenceSelection)=>void}) {
  const caps=selectedVideoModel(models,value)?.capabilities
  const [continuing,setContinuing]=useState<ResultRecord|null>(null)
  const [advanced,setAdvanced]=useState(false),[durationValid,setDurationValid]=useState(true),[upscaleValid,setUpscaleValid]=useState(true)
  const [upscaleRevision,setUpscaleRevision]=useState(0)
  const {plan,error}=useVideoResolution(value,caps)
  const showAdvanced=advancedOpen??advanced
  function changeAdvanced(open:boolean){setAdvanced(open);onAdvancedOpen?.(open)}
  return <div className="generation-page"><div className="generation-columns"><VideoComposer onReferenceSelection={onReferenceSelection} draftCache={draftCache} models={models} onImport={onImport} value={value} project={project} disabled={active} onChange={onChange} onImage={onImage} onProject={onProject}/><ComposerSplit/><section className="results-panel">{value.model_id==='minimax-h3'?<H3GenerationProgress projectId={project.id} job={job} active={active} queue={h3Queue} onCancel={onCancel}/>:active&&job&&<GenerationProgress job={job} active={active} onCancel={onCancel}/>}<ResultGallery projectId={project.id} results={project.results.filter(r=>r.media_type.startsWith('video'))} selectedSourceId={selectedSourceId} onSelectSource={onSelectSource} onContinue={result=>{onSelectSource(result);setContinuing(result)}} continuationDisabled={result=>active||!models.find(m=>m.id===(result.metadata?.model_id??'ltx-2.3'))?.ready}/></section></div>
    {error&&<div className="inline-error" role="alert">{error}</div>}<footer className="generation-toolbar"><VideoSettingsControls caps={caps} value={value} plan={plan} disabled={active} onChange={onChange} onAdvanced={()=>changeAdvanced(true)} onDurationValidity={setDurationValid} onUpscaleValidity={setUpscaleValid} upscaleRevision={upscaleRevision}/><GenerateButton active={active} queueCount={queueCount} hasCurrent={!!value.prompt.trim()} draftReady={durationValid&&upscaleValid&&modelReady&&!!value.prompt.trim()&&!!plan&&validVideoInputs(value,caps)} onClick={onGenerate} onQueue={onGenerateQueue}/>
    </footer>{showAdvanced&&<AdvancedVideoSettings caps={caps} value={value} plan={plan} onClose={()=>changeAdvanced(false)} onApply={next=>{onChange(next);setUpscaleRevision(n=>n+1);changeAdvanced(false)}}/>}
    {continuing&&(continuing.metadata?.model_id==='minimax-h3'
      ? <H3ContinuationDialog projectId={project.id} result={continuing} duration={value.duration_seconds} onClose={()=>setContinuing(null)} onSubmit={onContinue}/>
      : <ContinueVideoDialog projectId={project.id} result={continuing} defaults={value} onClose={()=>setContinuing(null)} onSubmit={onContinue}/>)}
  </div>
}
