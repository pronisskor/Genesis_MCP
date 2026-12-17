import type { components } from '../generated/api'
export type CutRequest=components['schemas']['CutRequest']
export type CutRemoval=Required<components['schemas']['CutRemoval']>
export interface CutSource {id:string;name:string;duration:number;width:number;height:number;has_audio:boolean;result_id?:string|null}
export interface CutScript {id:string;name:string;characters:number;encoding:string;version:number}
export interface CutAnalysis {id:string;source_id:string;script_id:string|null;state:string;edit_id:string|null;summary:Record<string,unknown>;error?:string|null;created_at:string}
export interface CutEdit {id:string;analysis_id:string;source_id:string;version:number;removals:CutRemoval[];timeline:{start:number;end:number;output_start:number;output_end:number}[]}
export interface CutInventory {sources:CutSource[];scripts:CutScript[];analyses:CutAnalysis[];edits:CutEdit[]}
export const emptyCutInventory=():CutInventory=>({sources:[],scripts:[],analyses:[],edits:[]})
export const defaultCut=(project_id:string):CutRequest=>({project_id,source_id:'',operation:'auto',preset:'shorts',script_id:null,analysis_id:null,edit_id:null,edit_version:null,aspect:null,resolution:'original'})
export function cutEntry(request:CutRequest,source?:CutSource){return{kind:'cut' as const,title:`컷 편집 · ${source?.name||'영상'}`.slice(0,120),request:structuredClone(request)}}
export function toggleCut(edit:CutEdit,index:number):CutRemoval[]{
  if(!Number.isSafeInteger(index)||index<0||index>=edit.removals.length)throw Error('편집 구간을 선택하세요.')
  return edit.removals.map((row,n)=>n===index?{...row,enabled:!row.enabled,locked:true}:{...row})
}
export const cutTime=(seconds:number)=>`${Math.floor(seconds/60)}:${(seconds%60).toFixed(2).padStart(5,'0')}`
