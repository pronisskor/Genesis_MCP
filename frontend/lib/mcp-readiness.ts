import type {Health} from './client'
export function appReady(health:Health|null|undefined){return health?.status==='ready'&&health.backend_ready!==false}
export async function waitForAppHealth(read:<T>(route:string,body?:unknown,method?:string,signal?:AbortSignal)=>Promise<T>,signal:AbortSignal):Promise<Health>{
  const deadline=Date.now()+600000
  while(true){
    signal.throwIfAborted()
    const health=await read<Health>('/health',undefined,undefined,signal)
    if(appReady(health)||health.setup_required||health.backend_error)return health
    if(Date.now()>=deadline)throw Error('프로그램 준비 시간이 초과됐습니다. 다시 실행해 주세요.')
    await new Promise<void>((resolve,reject)=>{const abort=()=>{clearTimeout(timer);reject(signal.reason)},timer=setTimeout(()=>{signal.removeEventListener('abort',abort);resolve()},250);signal.addEventListener('abort',abort,{once:true})})
  }
}
