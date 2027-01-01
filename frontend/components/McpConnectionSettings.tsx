import {useEffect,useState} from 'react'
import {api} from '../lib/client'
import {t} from '../lib/i18n'
import '../mcp-connections.css'

type Access={enabled:boolean;codex?:boolean}
const readAccess=()=>api<Access>('/_gui/mcp/access')

export function McpConnectionSettings({busy,onBusy}:{busy:boolean;onBusy:(value:boolean)=>void}){
  const [enabled,setEnabled]=useState<boolean|null>(null)
  const [changing,setChanging]=useState(false)
  const [error,setError]=useState(''),[notice,setNotice]=useState('')
  useEffect(()=>{
    let live=true
    void readAccess().then(value=>{if(live)setEnabled(value.enabled)})
      .catch(()=>{if(live)setError('MCP 연결 상태를 확인하지 못했습니다.')})
    return()=>{live=false}
  },[])
  async function change(allow:boolean){
    if(!window.genesis?.mcpSetup||changing)return
    setChanging(true);onBusy(true);setError('');setNotice('')
    try{
      const result=await window.genesis.mcpSetup({action:allow?'enable':'disable'}) as Access
      setEnabled(result.enabled)
      if(result.enabled&&result.codex)setNotice('Codex를 다시 열면 연결됩니다.')
    }catch{
      setError('MCP 연결 설정을 변경하지 못했습니다. 다시 시도해 주세요.')
      try{setEnabled((await readAccess()).enabled)}catch{setEnabled(null)}
    }finally{setChanging(false);onBusy(false)}
  }
  return <section className="preference-section mcp-access">
    <label className="preference-toggle">
      <span>{t('MCP 연결 허용')}</span>
      <input id="mcp-access" type="checkbox" role="switch" checked={enabled===true}
        disabled={enabled===null||busy||!window.genesis?.mcpSetup} onChange={e=>void change(e.target.checked)}/>
    </label>
    <p className="hint" role="status">{t(changing?'MCP 연결 설정을 적용하고 있습니다…':notice||'모든 프로젝트와 기능을 허용합니다. 이 PC에 Codex 설정이 있으면 자동 등록합니다.')}</p>
    {error&&<p className="error-text" role="alert">{t(error)}</p>}
  </section>
}
