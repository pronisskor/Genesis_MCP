import {useCallback,useEffect,useState} from 'react'
import {api,type JobSnapshot} from '../lib/client'
import {emptyCutInventory,type CutInventory} from '../lib/cut-edit'
export function useCutEdit(projectId:string,job:JobSnapshot|null,revision:unknown){
  const [inventory,setInventory]=useState<CutInventory>(emptyCutInventory)
  const [error,setError]=useState('')
  const refresh=useCallback(async()=>{const next=await api<CutInventory>(`/projects/${projectId}/cut`);setInventory(next);return next},[projectId])
  useEffect(()=>{let live=true;setInventory(emptyCutInventory());void api<CutInventory>(`/projects/${projectId}/cut`).then(v=>{if(live)setInventory(v)}).catch(e=>{if(live)setError(e.message)});return()=>{live=false}},[projectId])
  useEffect(()=>{void refresh().catch(e=>setError(e.message))},[refresh,job?.id,job?.state,revision])
  return{inventory,refresh,error,setError}
}
