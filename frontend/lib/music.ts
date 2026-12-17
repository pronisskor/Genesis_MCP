import type {components} from '../generated/api'
export type MusicRequest=components['schemas']['MusicRequest']
export type MusicJob={id:string;project_id:string;state:string;phase:string;progress:number;error:string|null;output_id:string|null;elapsed_seconds:number;request:MusicRequest}
export type MusicResult={id:string;name:string;duration_seconds:number;created_at:string;request:MusicRequest;elapsed_seconds:number}
export type MusicQueue={items:{id:string;state:string;request:MusicRequest;job_id:string|null;output_id:string|null;error:string|null}[];state:string;current_job:string|null}
export type MusicHealth={ready:boolean;active:boolean;busy:boolean;reason:string;setup:{active:boolean;state:string;progress:number;error:string|null}}
export const defaultMusic=(project_id:string):MusicRequest=>({project_id,caption:'',lyrics:'',instrumental:false,duration_seconds:120,language:'ko',bpm:120,seed:null,timesignature:'4',keyscale:'E minor'})
async function connection(){if(!window.genesis)throw Error('앱에서 노래 생성을 열어 주세요.');return window.genesis.connection()}
export async function musicApi<T>(route:string,body?:unknown,method?:string):Promise<T>{
 const c=await connection(),r=await fetch(c.baseUrl+route,{method:method??(body===undefined?'GET':'POST'),headers:{'X-Genesis-Token':c.token,'Content-Type':'application/json'},body:body===undefined?undefined:JSON.stringify(body)})
 if(!r.ok){let message='요청을 처리하지 못했습니다. 다시 시도해 주세요.';try{const data=await r.json();if(typeof data.detail==='string')message=data.detail}catch{}throw Error(message)}
 return r.json()
}
export async function musicAudioUrl(project:string,id:string,kind='mp3'){const c=await connection();return c.baseUrl+`/projects/${encodeURIComponent(project)}/music/results/${encodeURIComponent(id)}/${kind}?token=${encodeURIComponent(c.token)}`}
export const musicPhases:Record<string,string>={preparing:'노래를 준비하고 있어요',composing:'가사와 멜로디를 만들고 있어요',generating:'노래를 만들고 있어요',decoding:'소리를 완성하고 있어요',saving:'노래를 저장하고 있어요',completed:'노래가 완성됐어요',cancelling:'생성을 멈추고 있어요',cancelled:'생성을 중지했습니다',failed:'노래를 완성하지 못했습니다',interrupted:'중단된 작업입니다'}
