import {validImageRequest} from '../lib/image-requests'
import {GenerateButton} from '../components/GenerateButton'
import { t } from '../lib/i18n'
import { Sparkles } from 'lucide-react'
import type { ImageRequest, ProjectRecord, JobSnapshot, ResultRecord } from '../lib/client'
import { ImageComposer } from '../components/ImageComposer'
import { ResultGallery } from '../components/ResultGallery'
import { GenerationProgress } from '../components/GenerationProgress'
import { ComposerSplit } from '../components/WorkspacePanes'
export function ImageGeneration({queueCount=0,modelReady,project,value,active,job,onChange,onGenerate,onGenerateQueue,onCancel,onMakeVideo,selectedSourceId,onSelectSource,onImport,onProject,onReadyChange}:{queueCount?:number;modelReady:boolean;project:ProjectRecord;value:ImageRequest;active:boolean;job:JobSnapshot|null;onChange:(value:ImageRequest)=>void;onGenerate:()=>void;onGenerateQueue?:()=>void;onCancel:()=>void;onMakeVideo?:(result:ResultRecord)=>void;selectedSourceId?:string;onSelectSource?:(result:ResultRecord)=>void;onImport?:(files?:File[])=>Promise<string[]>;onProject?:(project:ProjectRecord)=>void;onReadyChange?:()=>void}){
  const valid=validImageRequest(value)
  return <div className="generation-page"><div className="generation-columns"><ImageComposer project={project} onImport={onImport} onProject={onProject} onReadyChange={onReadyChange} value={value} disabled={active} onChange={onChange}/><ComposerSplit/><section className="results-panel">{active&&job&&<GenerationProgress job={job} active={active} onCancel={onCancel}/>}<ResultGallery selectedSourceId={selectedSourceId} onSelectSource={onSelectSource} projectId={project.id} results={project.results.filter(r=>r.media_type.startsWith('image'))} onMakeVideo={onMakeVideo} makeVideoDisabled={active}/></section></div><footer className="generation-toolbar image-toolbar"><span className="muted">{t("한 번에 {count}장의 이미지를 만듭니다.",{count:value.num_images})}</span><GenerateButton active={active} queueCount={queueCount} hasCurrent={!!value.prompt.trim()} draftReady={modelReady&&valid} onClick={onGenerate} onQueue={onGenerateQueue}/></footer></div>
}
