import {useEffect,useRef,useState} from 'react'
import type {UpdateStatus} from '../lib/client'
import {t} from '../lib/i18n'

export function UpdateSettings(){
  const [status,setStatus]=useState<UpdateStatus|null>(null),[requesting,setRequesting]=useState(false)
  const checking=useRef(false)
  const failed=()=>setStatus(previous=>({currentVersion:previous?.currentVersion||'',state:'failed',availableVersion:null,canCheck:!!window.genesis}))
  useEffect(()=>{
    let live=true,reading=false
    async function refresh(){
      if(reading||checking.current)return
      reading=true
      try{
        const value=window.genesis?await window.genesis.updateStatus():{currentVersion:'',state:'development' as const,availableVersion:null,canCheck:false}
        if(live)setStatus(value)
      }catch{if(live)failed()}finally{reading=false}
    }
    void refresh()
    const interval=setInterval(()=>void refresh(),1000)
    return()=>{live=false;clearInterval(interval)}
  },[])
  async function check(){
    if(checking.current||!window.genesis||!status?.canCheck||status.state==='checking')return
    checking.current=true;setRequesting(true)
    try{setStatus(await window.genesis.checkUpdates())}catch{failed()}
    finally{checking.current=false;setRequesting(false)}
  }
  const state=requesting?'checking':status?.state
  const labels={not_checked:'확인 전',checking:'업데이트 확인 중',current:'최신 버전',not_published:'업데이트 채널 준비 중',authentication_required:'GitHub 연결 필요',failed:'업데이트 확인 실패',development:'개발 실행 · 확인 불가',disabled:'자동 업데이트 사용 불가'} as const
  const message=state==='downloaded'?t('v{version} 다운로드 완료 · 다음 실행 시 적용',{version:status?.availableVersion||''}):t(labels[state as keyof typeof labels]||'업데이트 상태 확인 중')
  return <section className="preference-section" aria-label={t('자동 업데이트')}>
    <h3>{t('자동 업데이트')}</h3>
    <p className="hint">{t('현재 버전')} · {status?.currentVersion?'v'+status.currentVersion:'—'}</p>
    <p role="status" id="app-update-status" aria-live="polite">{message}</p>
    <button id="app-check-updates" className="secondary" disabled={!status?.canCheck||requesting||state==='checking'} onClick={()=>void check()}>{t(state==='checking'?'확인 중…':'업데이트 확인')}</button>
  </section>
}
