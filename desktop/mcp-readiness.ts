export interface BackendReadiness {
  backend_ready?:boolean;backend_starting?:boolean;setup_required?:boolean;backend_error?:boolean;state?:string
}
/** A broker connection is available before its Python service is ready. */
export async function waitForBackend(read:()=>Promise<BackendReadiness|undefined>,signal:AbortSignal,timeout=600000):Promise<'ready'|'needs_setup'|'failed'> {
  const deadline=Date.now()+timeout
  while(true){
    signal.throwIfAborted()
    let status:BackendReadiness|undefined
    try{status=await read()}catch{signal.throwIfAborted();return 'failed'}
    signal.throwIfAborted()
    if(status?.backend_ready&&status.state!=='draining')return 'ready'
    if(status?.backend_error)return 'failed'
    if(status?.setup_required)return 'needs_setup'
    if(!status||Date.now()>=deadline)return 'failed'
    await new Promise<void>((resolve,reject)=>{const abort=()=>{clearTimeout(timer);reject(signal.reason)},timer=setTimeout(()=>{signal.removeEventListener('abort',abort);resolve()},250);signal.addEventListener('abort',abort,{once:true})})
  }
}
