// Reserve connections for project/save requests. The backend's extraction limit
// does not limit the number of HTTP requests waiting for a preview.
type Pending = {url:string;controller:AbortController;cancelled:boolean;ready:(blob:Blob)=>void}
const waiting:Pending[]=[]
let running=0
const limit=2

function pump(){
  while(running<limit&&waiting.length){
    const task=waiting.shift()!
    if(task.cancelled)continue
    running++
    void fetch(task.url,{signal:task.controller.signal,cache:'default'})
      .then(async response=>{
        if(!response.ok)return
        const blob=await response.blob()
        if(!task.cancelled)task.ready(blob)
      }).catch(()=>{/* An unavailable preview must never block the workspace. */})
      .finally(()=>{running--;pump()})
  }
}

export function requestResultThumbnail(url:string,ready:(blob:Blob)=>void){
  const task:Pending={url,ready,controller:new AbortController(),cancelled:false}
  waiting.push(task);pump()
  return ()=>{
    task.cancelled=true;task.controller.abort()
    const index=waiting.indexOf(task)
    if(index>=0)waiting.splice(index,1)
  }
}
