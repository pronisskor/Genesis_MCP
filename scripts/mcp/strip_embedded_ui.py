"""Remove embedded chat views while retaining manual generation and UI commands."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
state = json.loads((ROOT.parent / '.code-edit/state.json').read_text(encoding='utf-8-sig'))
assert state['current_task_id'] == 'TASK-03' and state['tasks']['TASK-03']['status'] == 'RUNNING'


def update(name, transform):
    path = ROOT / name
    before = path.read_text(encoding='utf-8')
    after = transform(before)
    assert after != before, name
    path.write_text(after, encoding='utf-8')
def region(text, start, end, value=''):
    assert text.count(start) == 1, start
    a = text.index(start)
    b = text.index(end, a + len(start))
    return text[:a] + value + text[b:]


hook = ROOT / 'frontend/hooks/useAgentOperations.ts'
(ROOT / 'frontend/hooks/useAppOperations.ts').write_text(hook.read_text(encoding='utf-8').replace('useAgentOperations', 'useAppOperations').replace('genesis-agent-consumer', 'genesis-mcp-ui-consumer'), encoding='utf-8')

def app(text):
    text = '\n'.join(line for line in text.split('\n') if 'from \'./components/AgentPanel\'' not in line and 'const registerChat=' not in line and 'const agentPanel=<' not in line and '    chatScroll:' not in line)
    text = text.replace('type ChatView, ', '')
    text = text.replace('useAgentOperations', 'useAppOperations')
    text = text.replace(',[chatRevision,setChatRevision]=useState(0)', '')
    text = text.replace(',chatControl=useRef<ChatPanelControl|null>(null)', '')
    old = "const [chatBusy,setChatBusy]=useState(false),[agentVisible,setAgentVisible]=useState(true),[settingsRevision,setSettingsRevision]=useState(0)"
    assert old in text
    text = text.replace(old, 'const [settingsRevision,setSettingsRevision]=useState(0)', 1)
    text = text.replace('||chatBusy', '').replace('chatBusy||', '')
    text = region(text, '  async function applyChat(', '  const cancel=')
    text = text.replace(',agentVisible', '')
    text = region(text, "      if(args.panel==='agent')", "      else if(args.panel==='settings')", "      if(args.panel==='settings')")
    # The replacement keeps the following original condition body, not a second if.
    text = text.replace("if(args.panel==='settings')      else if(args.panel==='settings')", "if(args.panel==='settings')")
    text = text.replace('agentDraftEpoch', 'operationDraftEpoch').replace('agentRequestEpochs', 'operationRequestEpochs').replace('prepareAgent', 'prepareOperation')
    text = text.replace('useAppOperations(ready,', "useAppOperations(ready&&health.status==='ready',")
    a = text.index('<button className={`icon-button agent-toggle ')
    b = text.index('</button>', a) + len('</button>')
    text = text[:a] + '<button className="secondary mcp-connect-button" onClick={()=>{setSettingsTab(\'agent\');setSettingsOpen(true)}}><Bot size={17}/>MCP 연결</button>' + text[b:]
    text = text.replace('{agentVisible&&agentPanel}', '').replace('agent={agentVisible?agentPanel:null}', 'agent={null}')
    text = text.replace(' beforeSend={prepareOperation} onChatView={applyChat} onChatBusy={setChatBusy}', '')
    assert all(value not in text for value in ['AgentPanel','ChatPanelControl','chatBusy','agentVisible','applyChat','onChatView','setChatBusy'])
    return text
update('frontend/App.tsx', app)

def video(text):
    text = text.replace(', type ChatView', '')
    text = text.replace(',beforeSend,onChatView,onChatBusy', '')
    text = text.replace('beforeSend:()=>Promise<void>;onChatView:(view:ChatView)=>Promise<void>;onChatBusy:(busy:boolean)=>void;', '')
    text = text.replace(' beforeSend={beforeSend} onChatView={onChatView} onBusy={onChatBusy}', '')
    return text
update('frontend/views/VideoGeneration.tsx', video)
update('frontend/components/AppSettings.tsx', lambda text: text.replace("import {PromptSettings} from './PromptSettings'", "import {McpConnectionSettings} from './McpConnectionSettings'").replace("['agent',Bot,'에이전트']", "['agent',Bot,'MCP 연결']").replace("<PromptSettings health={health} theme={prefs.theme==='dark'?'dark':'light'} onThemeChange={async theme=>onChange({theme})} onClose={onClose} embedded onBusy={setBusy}/>", '<McpConnectionSettings/>'))
update('frontend/lib/app-operations.ts', lambda text: '\n'.join(line for line in text.split('\n') if not any(value in line for value in ["'ui.chat_scroll':", "'agent.setup':", '  chatScroll:'])))
update('frontend/lib/client.ts', lambda text: '\n'.join(line for line in text.split('\n') if '  agentSetup(provider:' not in line))
update('desktop/main.ts', lambda text: '\n'.join(line for line in text.split('\n') if 'import { agentSetupPage }' not in line and "ipcMain.handle('genesis:agent-setup'" not in line))
update('desktop/preload.ts', lambda text: '\n'.join(line for line in text.split('\n') if '  agentSetup:' not in line))

manual = '''import {useEffect,useRef,useState} from 'react'
import {X,Film} from 'lucide-react'
import {api,type VideoContinuationRequest,type VideoRequest,type ResultRecord,type MediaInfo} from '../lib/client'
import {t} from '../lib/i18n'
import {resultName} from '../lib/generation-time'

export function ContinueVideoDialog({projectId,result,defaults,onClose,onSubmit}:{projectId:string;result:ResultRecord;defaults:VideoRequest;onClose:()=>void;onSubmit:(request:VideoContinuationRequest)=>Promise<boolean>}){
 const [prompt,setPrompt]=useState(''),[negative,setNegative]=useState('')
 const [duration,setDuration]=useState(defaults.duration_seconds),[seed,setSeed]=useState(()=>String(crypto.getRandomValues(new Uint32Array(1))[0]))
 const [sampler,setSampler]=useState(defaults.sampler),[info,setInfo]=useState<MediaInfo|null>(null)
 const [error,setError]=useState(''),[submitting,setSubmitting]=useState(false)
 const form=useRef<HTMLFormElement>(null),busy=useRef(false)
 useEffect(()=>{
  let live=true;const previous=document.activeElement as HTMLElement|null
  void api<MediaInfo>(`/projects/${projectId}/video/continuation/${result.id}`).then(value=>{if(live)setInfo(value)}).catch(error=>{if(live)setError(error.message)})
  form.current?.querySelector('textarea')?.focus()
  const key=(event:KeyboardEvent)=>{
   if(event.key==='Escape'&&!busy.current)onClose()
   if(event.key==='Tab'){
    const elements=Array.from(form.current?.querySelectorAll<HTMLElement>('button:not(:disabled),textarea:not(:disabled),input:not(:disabled),select:not(:disabled)')||[])
    if(event.shiftKey&&document.activeElement===elements[0]){event.preventDefault();elements.at(-1)?.focus()}
    else if(!event.shiftKey&&document.activeElement===elements.at(-1)){event.preventDefault();elements[0]?.focus()}
   }
  }
  document.addEventListener('keydown',key)
  return()=>{live=false;document.removeEventListener('keydown',key);previous?.focus()}
 },[projectId,result.id])
 const samplerValid=sampler==='euler'||sampler==='heun'
 const valid=samplerValid&&prompt.trim()&&Number.isFinite(duration)&&duration>=1&&/^\\d+$/.test(seed)&&Number.isSafeInteger(Number(seed))
 async function submit(){
  if(!valid||!info||busy.current||(sampler!=='euler'&&sampler!=='heun'))return
  busy.current=true;setSubmitting(true);setError('')
  try{
   if(await onSubmit({project_id:projectId,source_result_id:result.id,prompt,negative_prompt:negative,duration_seconds:duration,seed:Number(seed),sampler}))onClose()
   else setError(t('생성을 시작하지 못했습니다. 설정과 생성 상태를 확인하세요.'))
  }catch(error){setError((error as Error).message)}
  finally{busy.current=false;setSubmitting(false)}
 }
 return <div className="modal-overlay"><form ref={form} className="modal continuation-modal" role="dialog" aria-modal="true" aria-labelledby="continuation-title" onSubmit={event=>{event.preventDefault();void submit()}}>
  <button type="button" className="icon-button close" aria-label={t('닫기')} disabled={submitting} onClick={onClose}><X size={18}/></button>
  <h2 id="continuation-title"><Film size={20}/>{t('이어서 만들기')}</h2>
  <p className="muted">{t('마지막 화면을 시작으로 새 장면을 만들고 원본 영상에 연결합니다.')}</p>
  <div className="continuation-source"><strong>{resultName(result.path,result.metadata)}</strong><span>{info?`${info.width} × ${info.height} · ${info.fps} FPS`:t('원본 확인 중')}</span></div>
  <label className="stacked-label" htmlFor="continuation-prompt">{t('긍정 프롬프트')}</label>
  <textarea id="continuation-prompt" rows={5} required value={prompt} disabled={submitting} onChange={event=>setPrompt(event.target.value)}/>
  <label className="stacked-label" htmlFor="continuation-negative">{t('부정 프롬프트')}</label>
  <textarea id="continuation-negative" rows={2} value={negative} disabled={submitting} onChange={event=>setNegative(event.target.value)}/>
  <div className="continuation-controls"><label>{t('추가 영상 길이')}<input type="number" min={1} step="any" required value={duration} disabled={submitting} onChange={event=>setDuration(event.target.valueAsNumber)}/><small>{t('초')}</small></label>
   <label>{t('시드')}<input type="text" inputMode="numeric" required pattern="[0-9]+" value={seed} disabled={submitting} onChange={event=>setSeed(event.target.value)}/></label>
   <label>{t('샘플러')}<select value={sampler} disabled={submitting} onChange={event=>setSampler(event.target.value)}>{!samplerValid&&<option value={sampler}>{sampler} · {t('지원되지 않음')}</option>}<option value="euler">Euler</option><option value="heun">Heun</option></select></label></div>
  {error&&<p className="error-text" role="alert">{error}</p>}
  <footer className="modal-footer"><button type="button" className="secondary" disabled={submitting} onClick={onClose}>{t('취소')}</button><button type="submit" className="primary" disabled={!valid||!info||submitting}>{t(submitting?'요청 처리 중…':'생성하고 연결')}</button></footer>
 </form></div>
}
'''
(ROOT / 'frontend/components/ContinueVideoDialog.tsx').write_text(manual, encoding='utf-8')
for name in ['frontend/components/AgentPanel.tsx','frontend/components/PromptSettings.tsx','frontend/hooks/useAgentOperations.ts','desktop/agent-setup.ts']:
    file = ROOT / name
    assert file.resolve().is_relative_to(ROOT.resolve())
    file.unlink()
print(json.dumps({'embedded_ui_removed':True,'manual_continuation_retained':True,'native_clients_removed':False}))
