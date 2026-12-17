import { UiError, errorText, useUiMessage } from '../lib/i18n'
import { useCallback, useEffect, useRef, useState } from 'react'
import { api, type QueueRecord } from '../lib/client'

export function useQueue(projectId:string|undefined,onResults:()=>void){
  const [value,setValue]=useState<QueueRecord|null>(null),[error,setError]=useUiMessage()
  const count=useRef(0),epoch=useRef(0),query=useRef(0)
  const currentProject=useRef(projectId);currentProject.current=projectId
  const mutation=useRef<{id:string}|null>(null)
  const pendingRefresh=useRef<string|null>(null)
  const active=!!value&&['running','stopping'].includes(value.state||'')
  const refresh=useCallback(async()=>{
    if(!projectId)return null
    const version=epoch.current,request=++query.current
    const next=await api<QueueRecord>(`/projects/${projectId}/queue`)
    if(currentProject.current!==projectId||epoch.current!==version||query.current!==request||mutation.current?.id===projectId)return next
    const completed=next.items?.filter(i=>i.state==='completed').length||0
    if(completed!==count.current){count.current=completed;onResults()}
    if(pendingRefresh.current===projectId)pendingRefresh.current=null
    setValue(next);return next
  },[projectId,onResults])
  useEffect(()=>{
    let live=true;const version=++epoch.current,request=++query.current
    setValue(null);count.current=0;setError('')
    if(projectId)void api<QueueRecord>(`/projects/${projectId}/queue`).then(next=>{
      if(live&&currentProject.current===projectId&&epoch.current===version&&query.current===request&&mutation.current?.id!==projectId){
        count.current=next.items?.filter(i=>i.state==='completed').length||0;setValue(next)
      }
    }).catch(e=>{if(live&&epoch.current===version)setError(errorText(e))})
    return()=>{live=false}
  },[projectId])
  useEffect(()=>{if(!active)return;const timer=setInterval(()=>void refresh().catch(e=>{if(currentProject.current===projectId)setError(errorText(e))}),1000);return()=>clearInterval(timer)},[active,refresh,projectId])
  useEffect(()=>{
    const changed=(event:Event)=>{
      if(projectId&&(event as CustomEvent<{projectId:string}>).detail?.projectId===projectId){
        pendingRefresh.current=projectId
        if(mutation.current?.id!==projectId)void refresh().catch(error=>{if(currentProject.current===projectId)setError(errorText(error))})
      }
    }
    window.addEventListener('minigene-queue-updated',changed)
    return()=>window.removeEventListener('minigene-queue-updated',changed)
  },[projectId,refresh])
  const mutate=async(path:string,body?:unknown,method='POST')=>{
    if(!projectId)throw new UiError('프로젝트를 선택하세요.')
    if(mutation.current)throw new UiError('현재 목록 작업을 처리 중입니다.')
    const token={id:projectId};mutation.current=token;++epoch.current;++query.current
    try{
      const next=await api<QueueRecord>(`/projects/${projectId}/queue${path}`,body??{},method)
      if(currentProject.current===projectId){setValue(next);setError('')}
      return next
    }finally{
      if(mutation.current===token){
        mutation.current=null;++epoch.current;++query.current
        if(currentProject.current===projectId&&pendingRefresh.current===projectId)
          void refresh().catch(error=>{if(currentProject.current===projectId)setError(errorText(error))})
      }
    }
  }
  return {value,active,error,mutate,refresh}
}
