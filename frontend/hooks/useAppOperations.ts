import {useEffect,useRef,useState} from 'react'
import {api} from '../lib/client'
import {AppOperationDispatcher,ClaimedCommandExecutor,DesktopCommandRunner,type AgentUiContext,type DesktopCommand,type OperationHandlers,type OwnedDesktopCommand} from '../lib/app-operations'

export function useAppOperations(enabled:boolean,handlers:OperationHandlers,context:AgentUiContext){
  const latest=useRef({handlers,context});latest.current={handlers,context}
  const [error,setError]=useState(''),[connected,setConnected]=useState(false)
  useEffect(()=>{
    if(!enabled)return
    let stopped=false,timer:ReturnType<typeof setTimeout>,fetching=false,described=false,restored=false
    let consumerId=sessionStorage.getItem('genesis-mcp-ui-consumer')
    if(!consumerId){consumerId=crypto.randomUUID();sessionStorage.setItem('genesis-mcp-ui-consumer',consumerId)}
    const dispatcher=new AppOperationDispatcher(Object.fromEntries(Object.keys(latest.current.handlers).map(name=>[name,(args,progress)=>latest.current.handlers[name](args,progress)])),()=>latest.current.context)
    const executor=new ClaimedCommandExecutor({consumerId,
      read:id=>api<OwnedDesktopCommand>(`/desktop-commands/${encodeURIComponent(id)}?consumer_id=${encodeURIComponent(consumerId!)}`),
      dispatch:(command,waiting)=>dispatcher.execute(command,waiting)})
    const runner=new DesktopCommandRunner({consumerId,storage:localStorage,revision:()=>latest.current.context.revision,
      execute:(command,waiting)=>executor.execute(command,waiting),
      ack:(id,body)=>api(`/desktop-commands/${encodeURIComponent(id)}/receipt`,body),onError:value=>{if(!stopped)setError(value instanceof Error?value.message:String(value))}})
    async function describe(){
      let cursor:number|null=0;const seen=new Set<number>(),remote=new Set<string>()
      while(cursor!==null){
        if(seen.has(cursor))throw Error('앱 기능 목록의 다음 페이지를 확인하지 못했습니다.');seen.add(cursor)
        const page:{items:{operation_id:string;executor:string;connected:boolean}[];next_cursor:number|null}=await api(`/operations?cursor=${cursor}&limit=100`)
        for(const item of page.items)if(item.executor==='ui'||item.executor==='desktop')remote.add(item.operation_id)
        cursor=page.next_cursor??null
      }
      const missing=Object.keys(latest.current.handlers).filter(name=>!remote.has(name)),unsupported=[...remote].filter(name=>!Object.hasOwn(latest.current.handlers,name))
      if(missing.length||unsupported.length)throw Error('앱 기능 연결 목록이 일치하지 않습니다: '+[...missing,...unsupported].join(', '))
      described=true;if(!stopped)setConnected(true)
    }
    async function poll(){
      if(stopped||fetching)return
      fetching=true
      try{
        if(!described)await describe()
        if(!restored){await runner.restorePending();restored=true}
        await runner.retryReceipts()
        const page=await api<{commands:DesktopCommand[]}>('/desktop-commands/claim',{consumer_id:consumerId})
        if(!stopped)for(const command of page.commands)void runner.handle(command)
      }catch(value){if(!stopped){setConnected(false);setError(value instanceof Error?value.message:String(value))}}
      finally{fetching=false;if(!stopped)timer=setTimeout(()=>void poll(),600)}
    }
    void poll()
    return()=>{stopped=true;clearTimeout(timer)}
  },[enabled])
  return {error,connected,clearError:()=>setError('')}
}
