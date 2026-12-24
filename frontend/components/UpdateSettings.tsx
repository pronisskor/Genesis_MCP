import {useEffect,useRef,useState} from 'react'
import type {UpdateStatus} from '../lib/client'
import {t} from '../lib/i18n'

export function UpdateSettings(){
  const [status,setStatus]=useState<UpdateStatus|null>(null),[requesting,setRequesting]=useState<'check'|'apply'|null>(null),[error,setError]=useState('')
  const checking=useRef<'check'|'apply'|null>(null)
  const failed=()=>setStatus(previous=>({currentVersion:previous?.currentVersion||'',state:'failed',availableVersion:null,canCheck:!!window.genesis}))
  useEffect(()=>{
    let live=true,reading=false
    async function refresh(){
      if(reading||checking.current==='check')return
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
    checking.current='check';setRequesting('check');setError('')
    try{setStatus(await window.genesis.checkUpdates())}catch{failed()}
    finally{checking.current=null;setRequesting(null)}
  }
  async function apply(){
    if(checking.current||!window.genesis||!status?.availableVersion)return
    checking.current='apply';setRequesting('apply');setError('')
    try{await window.genesis.applyUpdate()}
    catch(value){setError(value instanceof Error&&value.message.includes('SERVICE_DRAINING')?t('생성 작업과 MCP 연결을 종료한 뒤 다시 업데이트해 주세요.'):t('업데이트를 적용하지 못했습니다. 다시 시도해 주세요.'))}
    finally{checking.current=null;setRequesting(null)}
  }
  const state=requesting==='check'?'checking':status?.state
  const labels={not_checked:'확인 전',checking:'업데이트 확인 중',current:'최신 버전',not_published:'업데이트 채널 준비 중',authentication_required:'GitHub 연결 필요',failed:'업데이트 확인 실패',development:'개발 실행 · 확인 불가',disabled:'자동 업데이트 사용 불가'} as const
  const message=requesting==='apply'&&state==='downloaded'?t('업데이트를 적용하고 있습니다.'):state==='available'?t('v{version} 업데이트가 있습니다.',{version:status?.availableVersion||''}):state==='downloaded'?t('v{version} 다운로드 완료 · 업데이트를 눌러 적용',{version:status?.availableVersion||''}):state==='downloading'?t('업데이트 다운로드 중 · {percent}%',{percent:status?.progress??0}):t(labels[state as keyof typeof labels]||'업데이트 상태 확인 중')
  const busy=!!requesting||state==='checking'||state==='downloading'
  return <section className="preference-section" aria-label={t('앱 업데이트')}>
    <h3>{t('앱 업데이트')}</h3>
    <p className="hint">{t('현재 버전')} · {status?.currentVersion?'v'+status.currentVersion:'—'}</p>
    <p role="status" id="app-update-status" aria-live="polite">{message}</p>
    <p className="hint">{t('업데이트를 클릭할 때만 다운로드하고 적용합니다.')}</p>
    {state==='downloading'&&<progress max={100} value={status?.progress??0} aria-label={t('업데이트 다운로드 중')}/>}
    {error&&<p role="alert">{error}</p>}
    <button id="app-check-updates" className="secondary" disabled={!status?.canCheck||busy} onClick={()=>void check()}>{t(state==='checking'?'확인 중…':'업데이트 확인')}</button>
    {status?.availableVersion&&<button id="app-apply-update" className="primary" disabled={busy} onClick={()=>void apply()}>{t(requesting==='apply'?'업데이트 진행 중…':'업데이트')}</button>}
  </section>
}
