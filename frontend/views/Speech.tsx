import { useEffect, useId, useRef, useState } from 'react'
import { AudioLines, Check, ChevronDown, Download, FolderOpen, List, LoaderCircle, Mic, Pause, Play, Plus, Shuffle, SlidersHorizontal, Square, Star, Trash2, Upload, X } from 'lucide-react'
import { api, apiForm, speechAudioUrl, type Bridge } from '../lib/client'
import { errorText, useLanguage, useUiMessage } from '../lib/i18n'
import { ApiRequestError } from '../lib/request-status'
import {genders, ages, voiceTypes, deliveryStyles, defaultVoiceSettings, voiceSettings, type Voice, type VoiceSettings} from '../lib/speech'
import { emptySpeechQueue, speechQueueCounts, type SpeechClip as Clip, type SpeechQueueFilter, type SpeechQueueItem, type SpeechQueueSnapshot, type SpeechRequest } from '../lib/speech-queue'
import { SpeechPanes } from '../components/SpeechPanes'
import { SpeechQueue } from '../components/SpeechQueue'
import { SpeechName } from '../components/SpeechName'
import '../speech.css'

type SpeechJob = {
  id: string
  state: 'running' | 'completed' | 'failed' | 'cancelling' | 'cancelled'
  phase?: string
  error: string | null
  voice_id: string | null
}
type Mode = 'speech' | 'voice'
type Setup = { state: string; phase: string; active: boolean; error: string | null }
type SpeechHealth = { ready: boolean; setup?: Setup }
type SubmittedJob = SpeechJob & { mode: Mode }
type SpeechProps = { projectId: string; visible: boolean; disabled?: boolean; onBusy?: (busy: boolean) => void; onReady?: (ready: boolean | null) => void }

const selectedVoiceKey = 'genesis.speech.selectedVoice'
const scriptLimit = 8000
const isActive = (job: SpeechJob | null) => job?.state === 'running' || job?.state === 'cancelling'
const ordered = <T extends { created_at: string }>(items: T[]) => [...items].sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at))

function VoiceChoice<T extends string>({ label, options, value, onChange, disabled, language }: {
  label: string; options: Record<T, readonly [string, string]>; value: T | null; onChange: (value: T) => void; disabled: boolean; language: 0 | 1
}) {
  const name = useId()
  return <fieldset className="speech-choices" disabled={disabled}>
    <legend>{label}</legend>
    <div>{(Object.keys(options) as T[]).map(option => <label key={option}>
      <input type="radio" name={name} value={option} checked={value === option} onChange={() => onChange(option)}/>
      <span>{options[option][language]}</span>
    </label>)}</div>
  </fieldset>
}

export function Speech({ projectId, visible, disabled = false, onBusy, onReady }: SpeechProps) {
  const english = useLanguage() === 'en'
  const language = english ? 1 : 0
  const tr = (ko: string, en: string) => english ? en : ko
  const desktop = window.genesis as (Bridge & { showSpeech?(audioId: string): Promise<void> }) | undefined
  const [text, setText] = useState(''), [style, setStyle] = useState('')
  const [settings, setSettings] = useState<VoiceSettings>(defaultVoiceSettings)
  const [cloneMode, setCloneMode] = useState<'reference' | 'continuation'>('reference')
  const [voices, setVoices] = useState<Voice[]>([]), [clips, setClips] = useState<Clip[]>([])
  const [voiceListLoaded, setVoiceListLoaded] = useState(false)
  const [ready, setReady] = useState<boolean | null>(null)
  const [setup, setSetup] = useState<Setup | null>(null), [installing, setInstalling] = useState(false)
  const [selectedId, setSelectedId] = useState(() => {
    try { return localStorage.getItem(selectedVoiceKey) || '' }
    catch { return '' }
  })
  const selectionRef=useRef(selectedId)
  const restoredSelection=useRef(false)
  const [candidateId, setCandidateId] = useState(''), [playing, setPlaying] = useState('')
  const [job, setJob] = useState<SubmittedJob | null>(null), [starting, setStarting] = useState<Mode | null>(null)
  const [cancelling, setCancelling] = useState(false), [uploading, setUploading] = useState(false)
  const [savingFavorite, setSavingFavorite] = useState(false)
  const [savingAudio, setSavingAudio] = useState(false)
  const [voiceTab, setVoiceTab] = useState<'favorites' | 'new' | 'reference'>('favorites')
  const [managing, setManaging] = useState(false)
  const management = useRef(false)
  const [transcript, setTranscript] = useState('')
  const [queue, setQueue] = useState<SpeechQueueSnapshot>(emptySpeechQueue)
  const [queueLoaded, setQueueLoaded] = useState(false)
  const [queueFilter, setQueueFilter] = useState<SpeechQueueFilter | null>(null)
  const [queuePending, setQueuePending] = useState(false)
  const queueSubmission = useRef(false)
  const knownCompleted = useRef(new Set<string>())
  const editorRevision = useRef(0)
  const autoSelectSpeech = useRef<{ id: string; revision: number } | null>(null)
  const [error, setError] = useUiMessage()
  const activeAudio = useRef<HTMLAudioElement | null>(null)
  const submission = useRef(false)
  const fileInput = useRef<HTMLInputElement>(null)
  const scriptId = useId(), countId = useId(), styleId = useId(), voiceId = useId()
  const projectPath = `/projects/${encodeURIComponent(projectId)}/tts`
  const active = isActive(job)
  const queueActive = queue.state !== 'idle'
  const voiceBusy = starting !== null || active
  const busy = voiceBusy || queueActive || queuePending
  const blocked = disabled || managing || voiceBusy || uploading || !voiceListLoaded || installing || !!setup?.active
  const queueCounts = speechQueueCounts(queue, clips)
  const voicesById = new Map(voices.map(voice => [voice.id, voice]))
  const selected = voicesById.get(selectedId)
  const reference = selected?.label === '참고 목소리' ? selected : undefined
  const candidate = voicesById.get(candidateId)
  const favorites = ordered(voices.filter(voice => voice.favorite))

  useEffect(() => { setTranscript(reference?.transcript || '') }, [reference?.id, reference?.transcript])
  useEffect(() => {
    if (selected && !selected.transcript?.trim()) setCloneMode('reference')
  }, [selected?.id, selected?.transcript])

  useEffect(() => {
    if (!visible) return
    setQueueLoaded(false)
    const requests = new AbortController()
    const report = (value: unknown) => { if (!requests.signal.aborted) setError(errorText(value)) }
    void api<SpeechHealth>('/tts/health', undefined, undefined, requests.signal).then(value => {setReady(value.ready);setSetup(value.setup??null)}).catch(report)
    void api<Voice[]>('/tts/voices', undefined, undefined, requests.signal).then(value => {
      setVoices(value)
      setVoiceListLoaded(true)
      const previous=value.find(voice=>voice.id===selectionRef.current)
      if(previous && !restoredSelection.current)setSettings(voiceSettings(previous))
      restoredSelection.current=true
    }).catch(report)
    void api<Clip[]>(projectPath, undefined, undefined, requests.signal).then(setClips).catch(report)
    void api<SpeechQueueSnapshot>(`${projectPath}/queue`, undefined, undefined, requests.signal).then(value => {
      knownCompleted.current = new Set(value.items.filter(item => item.state === 'completed').map(item => item.id))
      setQueue(value)
      setQueueLoaded(true)
    }).catch(report)
    return () => requests.abort()
  }, [projectPath, visible, setError])

  useEffect(() => {
    if (!queueActive) return
    const request = new AbortController()
    let timer: ReturnType<typeof setTimeout>
    async function poll() {
      try {
        const next = await api<SpeechQueueSnapshot>(`${projectPath}/queue`, undefined, undefined, request.signal)
        if (request.signal.aborted) return
        setQueue(next)
        if (next.state === 'idle') return
      } catch (value) { if (request.signal.aborted) return; setError(errorText(value)) }
      timer = setTimeout(() => void poll(), 750)
    }
    timer = setTimeout(() => void poll(), 750)
    return () => { request.abort(); clearTimeout(timer) }
  }, [queueActive, projectPath, setError])

  const completedKey = queue.items.filter(item => item.state === 'completed').map(item => item.id).join(',')
  useEffect(() => {
    const completed = queue.items.filter(item => item.state === 'completed' && !knownCompleted.current.has(item.id))
    if (!completed.length) return
    const request = new AbortController()
    void Promise.all([api<Voice[]>('/tts/voices', undefined, undefined, request.signal), api<Clip[]>(projectPath, undefined, undefined, request.signal)]).then(([nextVoices, nextClips]) => {
      if (request.signal.aborted) return
      completed.forEach(item => knownCompleted.current.add(item.id))
      setVoices(nextVoices); setClips(nextClips)
      const pending = autoSelectSpeech.current
      const direct = completed.find(item => item.id === pending?.id)
      if (direct) {
        autoSelectSpeech.current = null
        const generated = nextVoices.find(voice => voice.id === direct.voice_id)
        if (generated && pending?.revision === editorRevision.current && generated.id !== selectionRef.current) selectVoice(generated.id, generated, false)
      }
    }).catch(value => { if (!request.signal.aborted) setError(errorText(value)) })
    return () => request.abort()
  }, [completedKey, projectPath, setError])

  useEffect(() => {
    const failed = queue.items.find(item => item.id === autoSelectSpeech.current?.id && item.state === 'failed')
    if (!failed) return
    autoSelectSpeech.current = null
    setError(failed.error || (english ? 'Audio generation failed.' : '음성 생성에 실패했습니다.'))
  }, [queue, english, setError])

  useEffect(() => {
    if(!visible || !setup?.active)return
    const requests=new AbortController()
    const timer=window.setInterval(()=>{
      void api<SpeechHealth>('/tts/health',undefined,undefined,requests.signal).then(value=>{setReady(value.ready);setSetup(value.setup??null)}).catch(value=>{if(!requests.signal.aborted)setError(errorText(value))})
    },2000)
    return ()=>{window.clearInterval(timer);requests.abort()}
  },[visible,setup?.active,setError])

  async function installModel(){
    setInstalling(true);setError('')
    try{
      const value=await api<SpeechHealth>('/tts/setup',{},'POST')
      setReady(value.ready);setSetup(value.setup??null)
    }catch(value){setError(errorText(value))}
    finally{setInstalling(false)}
  }

  useEffect(() => { onReady?.(ready) }, [onReady, ready])
  useEffect(() => { onBusy?.(busy) }, [onBusy, busy])
  useEffect(() => () => { onBusy?.(false) }, [onBusy])
  useEffect(() => {
    if (!visible) setPlaying('')
    return () => {
      activeAudio.current?.pause()
      activeAudio.current = null
    }
  }, [visible])

  function acceptSnapshot(next: SpeechJob) {
    setJob(current => {
      if (current?.id !== next.id || !isActive(current)) return current
      if (current.state === 'cancelling' && next.state === 'running') return current
      return { ...next, mode: current.mode }
    })
  }

  const jobId = job?.id
  useEffect(() => {
    if (!active || !jobId) return
    const request = new AbortController()
    let timer: ReturnType<typeof setTimeout>
    async function poll() {
      try {
        const next = await api<SpeechJob>(`/tts/jobs/${jobId}`, undefined, undefined, request.signal)
        if (request.signal.aborted) return
        acceptSnapshot(next)
        if (!isActive(next)) return
      } catch (value) {
        if (request.signal.aborted) return
        if (value instanceof ApiRequestError && value.issue.status === 404) {
          setJob(null)
          return
        }
      }
      timer = setTimeout(() => void poll(), 750)
    }
    timer = setTimeout(() => void poll(), 750)
    return () => { request.abort(); clearTimeout(timer) }
  }, [active, jobId])

  useEffect(() => {
    if (job?.state !== 'completed') return
    const request = new AbortController()
    if (job.mode === 'voice' && job.voice_id) { setCandidateId(job.voice_id); setVoiceTab('new') }
    const updateVoices = api<Voice[]>('/tts/voices', undefined, undefined, request.signal).then(value=>{
      setVoices(value)
      const generated=value.find(voice=>voice.id===job.voice_id)
      if(generated && job.voice_id!==selectionRef.current)selectVoice(generated.id,generated,false)
    })
    const updateClips = job.mode === 'speech' ? api<Clip[]>(projectPath, undefined, undefined, request.signal).then(setClips) : undefined
    void Promise.all([updateVoices, updateClips]).catch(value => { if (!request.signal.aborted) setError(errorText(value)) })
    return () => request.abort()
  }, [job, projectPath, setError])

  function selectVoice(id: string, voice = voicesById.get(id), userAction = true) {
    if (userAction) editorRevision.current++
    if (id !== selectionRef.current) setCloneMode('reference')
    selectionRef.current=id
    restoredSelection.current=true
    setSelectedId(id)
    if(voice)setSettings(voiceSettings(voice))
    try {
      if (id) localStorage.setItem(selectedVoiceKey, id)
      else localStorage.removeItem(selectedVoiceKey)
    } catch { /* Selection still works for this session. */ }
  }

  function changeIdentity(patch:Partial<VoiceSettings>) {
    selectVoice('')
    setSettings(current=>({...current,...patch}))
  }

  function storeVoice(voice: Voice) {
    setVoices(current => [...current.filter(item => item.id !== voice.id), voice])
  }

  async function generate(mode: Mode) {
    if (mode === 'speech') { await enqueue(true); return }
    if (!ready || blocked || queueActive || submission.current) return
    submission.current = true
    setStarting(mode)
    setJob(null)
    setError('')
    try {
      const accepted = await api<SpeechJob>('/tts/generate', {
        project_id: projectId, mode, text: '',
        ...settings,
        ...(style.trim() ? { style: style.trim() } : {}),
      })
      setJob({ ...accepted, mode })
    } catch (value) { setError(errorText(value)) }
    finally { submission.current = false; setStarting(null) }
  }

  async function enqueue(run: boolean, source?: Clip) {
    const script = (source?.text || text).trim()
    if (blocked || !queueLoaded || queueSubmission.current || !script || run && (!ready || queueActive)) return
    if (!source && selectedId && !selected) { setError(tr('목소리를 다시 선택하세요.', 'Select the voice again.')); return }
    const originalVoice = source ? voicesById.get(source.voice_id) : selected
    const request: SpeechRequest = source
      ? { ...voiceSettings(originalVoice || {id:'',label:'',created_at:'',audio_id:'',favorite:false}), ...source.request, project_id: projectId, mode: 'speech', text: script, voice_id: originalVoice?.id, clone_mode: originalVoice ? source.request?.clone_mode || 'reference' : 'reference' }
      : { project_id: projectId, mode: 'speech', text: script, ...settings, clone_mode: selected ? cloneMode : 'reference', ...(selected ? { voice_id: selected.id } : {}), ...(style.trim() ? { style: style.trim() } : {}) }
    const revision = editorRevision.current
    queueSubmission.current = true; setQueuePending(true); setError('')
    if (run) setJob(null)
    try {
      const item = await api<SpeechQueueItem>(`${projectPath}/queue`, request)
      setQueue(current => ({ ...current, items: [...current.items, item] }))
      if (run) {
        autoSelectSpeech.current = { id: item.id, revision }
        setQueue(await api<SpeechQueueSnapshot>(`${projectPath}/queue/start`, { item_ids: [item.id] }))
      }
    } catch (value) { setError(errorText(value)) }
    finally { queueSubmission.current = false; setQueuePending(false) }
  }

  async function queueAction(action: 'start' | 'stop' | 'remove', ids?: string[]) {
    if (queueSubmission.current || action === 'start' && (blocked || !ready || queueActive)) return
    queueSubmission.current = true; setQueuePending(true); setError('')
    if (action === 'start') autoSelectSpeech.current = null
    try {
      const path = action === 'remove' ? `${projectPath}/queue/${encodeURIComponent(ids![0])}` : `${projectPath}/queue/${action}`
      setQueue(await api<SpeechQueueSnapshot>(path, action === 'remove' ? undefined : ids ? { item_ids: ids } : {}, action === 'remove' ? 'DELETE' : 'POST'))
    } catch (value) { setError(errorText(value)) }
    finally { queueSubmission.current = false; setQueuePending(false) }
  }

  async function refreshLibrary() {
    const [nextVoices, nextClips, nextQueue] = await Promise.all([api<Voice[]>('/tts/voices'), api<Clip[]>(projectPath), api<SpeechQueueSnapshot>(`${projectPath}/queue`)])
    setVoices(nextVoices); setClips(nextClips); setQueue(nextQueue)
    if (selectionRef.current && !nextVoices.some(voice => voice.id === selectionRef.current)) selectVoice('')
  }

  async function manage(path: string, body?: unknown, method = 'DELETE') {
    if (management.current || busy || disabled) return
    management.current = true; setManaging(true); setError('')
    activeAudio.current?.pause(); setPlaying('')
    try { await api(path, body, method as 'DELETE' | 'PUT'); await refreshLibrary() }
    catch (value) { setError(errorText(value)) }
    finally { management.current = false; setManaging(false) }
  }

  function clearQueue(scope: SpeechQueueFilter, outputId?: string) {
    if (!outputId && !window.confirm(tr('이 탭의 목록을 모두 삭제할까요? 음성 결과는 유지됩니다.', 'Remove all entries in this tab? Audio results are kept.'))) return
    void manage(`${projectPath}/queue?scope=${scope}${outputId ? `&output_id=${encodeURIComponent(outputId)}` : ''}`)
  }

  function deleteResults(id?: string) {
    if (!id && !window.confirm(tr('생성 결과를 모두 삭제할까요? 저장한 목소리 카드는 유지됩니다.', 'Delete all audio results? Saved voice cards are kept.'))) return
    void manage(`${projectPath}/results${id ? `/${encodeURIComponent(id)}` : ''}`)
  }

  function clearVoices(scope: 'favorites' | 'generated' | 'reference') {
    const message = scope === 'favorites' ? tr('즐겨찾기를 모두 해제할까요? 목소리 카드는 유지됩니다.','Remove all favorites? Voice cards are kept.') : tr('이 탭의 목소리 카드를 모두 삭제할까요? 대기 목록은 기본 목소리로 바뀝니다.','Delete all voice cards in this tab? Pending entries will use the default voice.')
    if (window.confirm(message)) void manage(`/tts/voices?scope=${scope}`)
  }

  function loadQueueItem(item: SpeechQueueItem) {
    if (blocked) return
    const request = item.request
    selectVoice(request.voice_id || '')
    setSettings({ gender: request.gender, age: request.age, voice_type: request.voice_type, style_preset: request.style_preset })
    setCloneMode(request.clone_mode || 'reference')
    setText(request.text); setStyle(request.style || ''); setQueueFilter(null)
  }

  async function cancel() {
    if (job?.state !== 'running' || cancelling) return
    setCancelling(true)
    try { acceptSnapshot(await api<SpeechJob>(`/tts/jobs/${job.id}/cancel`, {})) }
    catch (value) { setError(errorText(value)) }
    finally { setCancelling(false) }
  }

  async function importReference(file: File) {
    if (blocked) return
    setUploading(true)
    setError('')
    const body = new FormData()
    body.append('file', file)
    try {
      const voice = await apiForm<Voice>(`/tts/reference?project_id=${encodeURIComponent(projectId)}`, body)
      storeVoice(voice)
      selectVoice(voice.id,voice); setVoiceTab('reference')
    } catch (value) { setError(errorText(value)) }
    finally { setUploading(false) }
  }

  async function favorite(voice: Voice) {
    if (savingFavorite) return
    setSavingFavorite(true)
    setError('')
    try {
      storeVoice(await api<Voice>(`/tts/voices/${encodeURIComponent(voice.id)}/favorite`, { favorite: !voice.favorite }, 'PUT'))
    } catch (value) { setError(errorText(value)) }
    finally { setSavingFavorite(false) }
  }

  async function saveAudio(id: string) {
    if (!desktop?.saveSpeech || savingAudio) return
    setSavingAudio(true)
    setError('')
    try { await desktop.saveSpeech(id) }
    catch (value) { setError(errorText(value)) }
    finally { setSavingAudio(false) }
  }

  async function showAudio(id: string) {
    try { await desktop?.showSpeech?.(id) }
    catch (value) { setError(errorText(value)) }
  }

  function playExclusive(audio: HTMLAudioElement) {
    if (activeAudio.current === audio) return
    activeAudio.current?.pause()
    activeAudio.current = audio
  }

  async function playVoice(voice: Voice) {
    if (playing === voice.id) {
      activeAudio.current?.pause()
      setPlaying('')
      return
    }
    const audio = new Audio(speechAudioUrl(voice.audio_id))
    playExclusive(audio)
    audio.onpause = audio.onended = () => { if (activeAudio.current === audio) setPlaying('') }
    setPlaying(voice.id)
    try { await audio.play() }
    catch (value) {
      if (activeAudio.current !== audio || value instanceof DOMException && value.name === 'AbortError') return
      setPlaying('')
      setError(tr('목소리를 재생하지 못했습니다.', 'Could not play the voice.'))
    }
  }

  function voiceLabel(voice: Voice) {
    if (voice.custom_name) return voice.custom_name
    if (voice.label === '참고 목소리') return tr('참고 목소리', 'Reference voice')
    if(!voice.style_preset)return voice.label
    const value=voiceSettings(voice)
    return [genders[value.gender][language],ages[value.age][language],voiceTypes[value.voice_type][language],deliveryStyles[value.style_preset][language]].join(' · ')
  }

  function favoriteButton(voice: Voice, showRemove = false) {
    const label = voice.favorite ? tr('즐겨찾기에서 제거', 'Remove from favorites') : tr('즐겨찾기에 추가', 'Add to favorites')
    return <button className="icon-button speech-favorite" type="button" disabled={savingFavorite || managing} onClick={event => {event.stopPropagation();void favorite(voice)}} aria-label={label} title={label}>
      {showRemove ? <X size={16} aria-hidden="true"/> : <Star size={17} fill={voice.favorite ? 'currentColor' : 'none'} aria-hidden="true"/>}
    </button>
  }

  function voiceCard(voice: Voice, mode: 'candidate' | 'favorite') {
    const name = voiceLabel(voice)
    const selected = selectedId === voice.id
    const isPlaying = playing === voice.id
    const playLabel = isPlaying ? tr('미리듣기 일시정지', 'Pause preview') : tr('미리듣기', 'Preview voice')
    const time = new Date(voice.created_at).toLocaleString(english ? 'en' : 'ko', { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit' })
    return <div className="speech-voice" data-voice-id={voice.id} data-selected={selected} key={voice.id} role="button" tabIndex={blocked?-1:0} aria-pressed={selected} aria-disabled={blocked} aria-label={name} onClick={()=>{if(!blocked)selectVoice(voice.id)}} onKeyDown={event=>{
      if(event.target===event.currentTarget && !blocked && (event.key==='Enter'||event.key===' ')){event.preventDefault();selectVoice(voice.id)}
    }}>
      <button className="speech-play" type="button" disabled={blocked} onClick={event => {event.stopPropagation();selectVoice(voice.id);void playVoice(voice)}} aria-label={playLabel} title={playLabel}>
        {isPlaying ? <Pause size={15} aria-hidden="true"/> : <Play size={15} aria-hidden="true"/>}
      </button>
      <div className="speech-voice-main">
        <SpeechName name={voice.custom_name || (voice.gender && voice.age ? `${genders[voiceSettings(voice).gender][language]} · ${ages[voiceSettings(voice).age][language]}` : name)} label={tr('목소리 이름','Voice name')} english={english} disabled={blocked} onSave={async name=>{
          storeVoice(await api<Voice>(`/tts/voices/${encodeURIComponent(voice.id)}/name`,{name},'PUT'))
        }}/>
        <button className="speech-voice-select" type="button" aria-pressed={selected} disabled={blocked} onClick={() => selectVoice(voice.id)}>
          <small>{selected ? tr('적용됨', 'Applied') : tr('생성에 사용', 'Use for speech')}</small>
        </button>
      </div>
      {favoriteButton(voice, mode === 'favorite')}
      <button className="icon-button" type="button" disabled={busy || blocked} aria-label={tr('목소리 삭제', 'Delete voice')} title={tr('목소리 삭제', 'Delete voice')} onClick={event => {event.stopPropagation();void manage(`/tts/voices/${encodeURIComponent(voice.id)}`)}}><Trash2 size={16}/></button>
    </div>
  }

  let status = ''
  if (queue.state === 'stopping' || cancelling || job?.state === 'cancelling') status = tr('취소 중…', 'Cancelling…')
  else if (starting || queuePending || job?.phase === 'preparing') status = tr('준비 중…', 'Preparing…')
  else if (active || queueActive) status = tr('생성 중…', 'Generating…')
  else if (job?.state === 'cancelled') status = tr('생성을 취소했습니다.', 'Generation cancelled.')
  const showFolder = tr('폴더에서 보기', 'Show in folder')
  const jobError = job?.state === 'failed' ? job.error || tr('음성 생성에 실패했습니다.', 'Audio generation failed.') : ''

  return <section className="speech-workspace" hidden={!visible} aria-label={tr('음성 생성', 'Speech generation')}>
    <div className="speech-toolbar">
      <button className="secondary" type="button" disabled={blocked || !queueLoaded || queuePending || !text.trim()} onClick={() => void enqueue(false)}><Plus size={16}/>{tr('목록에 추가', 'Add to list')}</button>
      <button className="speech-list-button" type="button" onClick={() => setQueueFilter('all')}><List size={16}/>{tr('생성 목록', 'Generation list')}<span>{queueCounts.all}</span></button>
      <button className="speech-list-button" type="button" onClick={() => setQueueFilter('pending')}>{tr('생성대기', 'Waiting')}<span>{queueCounts.pending}</span></button>
      <button className="speech-list-button" type="button" onClick={() => setQueueFilter('completed')}>{tr('생성완료', 'Completed')}<span>{queueCounts.completed}</span></button>
    </div>
    <SpeechPanes labels={[tr('대사와 목소리 목록 폭 조절', 'Resize script and voice library'), tr('목소리 목록과 생성 결과 폭 조절', 'Resize voice library and generated audio')]} left={<>
      {ready===false && <div className="speech-panel speech-install">
        <button className="primary" type="button" disabled={disabled||busy||installing||!!setup?.active} onClick={()=>void installModel()}>
          {installing||setup?.active?<LoaderCircle className="spin" size={16}/>:<Download size={16}/>}
          {installing||setup?.active?tr('음성 모델 설치 중…','Installing speech model…'):tr(setup?.state==='failed'?'음성 모델 다시 설치':'음성 모델 설치',setup?.state==='failed'?'Retry speech setup':'Install speech model')}
        </button>
        <span role="status">{setup?.error || (setup?.active ? ({download:tr('설치 파일 다운로드','Downloading installer'),python:tr('실행환경 준비','Preparing runtime'),packages:tr('음성 라이브러리 설치','Installing speech libraries'),model:tr('모델 다운로드 · 4.96GB','Downloading model · 4.96GB'),checking:tr('설치 확인','Checking installation')}[setup.phase]||tr('설치 준비','Preparing setup')) : tr('최초 한 번 · 모델 4.96GB + 실행환경','One-time setup · 4.96GB model + runtime'))}</span>
      </div>}
      <form className="speech-panel speech-composer" onSubmit={event => { event.preventDefault(); void generate('speech') }}>
        <h2><label htmlFor={scriptId}>{tr('대사', 'Script')}</label><small id={countId} className="muted" style={{ marginLeft: 'auto' }}>{text.length.toLocaleString()} / {scriptLimit.toLocaleString()}</small></h2>
        <textarea id={scriptId} className="speech-script" aria-describedby={countId} placeholder={tr('읽을 대사를 입력하세요.', 'Enter the script to read.')} maxLength={scriptLimit} value={text} onChange={event => { editorRevision.current++; setText(event.target.value) }}/>
        <div className="speech-settings">
          <label className="speech-voice-picker" htmlFor={voiceId}><span><AudioLines size={17}/>{tr('목소리','Voice')}</span>
            <select id={voiceId} aria-label={tr('목소리','Voice')} value={selectedId} disabled={blocked} onChange={event=>selectVoice(event.target.value)}>
              <option value="">{tr('기본 목소리','Default voice')}</option>
              {selected && !selected.favorite && <option value={selected.id}>{voiceLabel(selected)}</option>}
              {favorites.map(voice=><option key={voice.id} value={voice.id}>{voiceLabel(voice)}</option>)}
              {selectedId && !selected && <option value={selectedId}>{tr('목소리를 다시 선택하세요.','Select the voice again.')}</option>}
            </select>
          </label>
          {selected && <div className="speech-clone-mode" role="group" aria-label={tr('복제 방식','Cloning mode')}>
            <button className="secondary" type="button" aria-pressed={cloneMode === 'reference'} disabled={blocked} onClick={() => {editorRevision.current++;setCloneMode('reference')}}>{tr('목소리 복제','Voice clone')}</button>
            <button className="secondary" type="button" aria-pressed={cloneMode === 'continuation'} disabled={blocked || !selected.transcript?.trim()} title={tr('참고 대사가 있는 목소리로 말투까지 복제합니다.','Use a voice with a reference transcript to clone its delivery.')} onClick={() => {editorRevision.current++;setCloneMode('continuation')}}>{tr('대사로 복제','Transcript clone')}</button>
          </div>}
          <VoiceChoice label={tr('스타일','Style')} options={deliveryStyles} value={settings.style_preset} onChange={style_preset=>{editorRevision.current++;setSettings(current=>({...current,style_preset}))}} disabled={blocked || !!selected && cloneMode === 'continuation'} language={language}/>
        </div>
        <details className="speech-options">
          <summary><SlidersHorizontal size={16} aria-hidden="true"/>{tr('직접 묘사', 'Custom description')}<ChevronDown size={16} aria-hidden="true"/></summary>
          <div>
            <label htmlFor={styleId}>{tr('직접 입력', 'Custom style')}</label>
            <input id={styleId} value={style} maxLength={200} disabled={blocked || !!selected && cloneMode === 'continuation'} placeholder={tr('예: 속삭이듯 느리게', 'e.g. slowly, in a whisper')} onChange={event => { editorRevision.current++; setStyle(event.target.value) }}/>

          </div>
        </details>
        <div className="speech-actions">
          <button className="primary" type="submit" disabled={blocked || !queueLoaded || queueActive || queuePending || !ready || !text.trim()}><Mic size={17}/>{tr('음성 생성', 'Generate speech')}</button>
          {queueActive ? <button className="secondary" type="button" disabled={queue.state === 'stopping' || queuePending} onClick={() => void queueAction('stop')}><Square size={14}/>{tr('목록 중지', 'Stop queue')}</button>
            : voiceBusy && <button className="secondary" type="button" disabled={job?.state !== 'running' || cancelling} onClick={() => void cancel()}>{tr('취소', 'Cancel')}</button>}
          <span role="status">{busy && <LoaderCircle className="spin" size={15} aria-hidden="true"/>}{status || (ready === false ? tr('음성 모델 준비 필요', 'Speech model setup required') : '')}</span>
        </div>
        {(jobError || error) && <p className="speech-error" role="alert">{jobError || error}</p>}
      </form>
    </>} center={<>
      <section className="speech-panel speech-library">
        <div className="speech-queue-tabs speech-voice-tabs" role="tablist" aria-label={tr('목소리 선택', 'Voice selection')}>
          {(['favorites','new','reference'] as const).map((tab,index) => <button key={tab} type="button" role="tab" aria-selected={voiceTab === tab} onClick={() => setVoiceTab(tab)}>{[tr('즐겨찾기','Favorites'),tr('새 목소리','New voice'),tr('참고 음성','Reference')][index]}</button>)}
        </div>
        <div role="tabpanel" aria-label={voiceTab === 'favorites' ? tr('즐겨찾기','Favorites') : voiceTab === 'new' ? tr('새 목소리','New voice') : tr('참고 음성','Reference')}>
          {voiceTab === 'favorites' && <>
            <h2><Star size={18}/>{tr('즐겨찾기','Favorites')}<button className="secondary speech-heading-action" type="button" onClick={() => setVoiceTab('new')}><Plus size={15}/>{tr('추가','Add')}</button></h2>
            {!!favorites.length && <button className="secondary" type="button" disabled={busy || blocked} onClick={() => clearVoices('favorites')}>{tr('전체 해제','Clear favorites')}</button>}
            {favorites.length ? <div className="speech-voices">{favorites.map(voice => voiceCard(voice,'favorite'))}</div> : <p className="speech-empty">{tr('별을 눌러 목소리를 추가하세요.','Click a star to add a voice.')}</p>}
          </>}
          {voiceTab === 'new' && <>
            <div className="speech-settings">          <VoiceChoice label={tr('성별','Gender')} options={genders} value={reference?null:settings.gender} onChange={gender=>changeIdentity({gender})} disabled={blocked} language={language}/>
          <VoiceChoice label={tr('나이','Age')} options={ages} value={reference?null:settings.age} onChange={age=>changeIdentity({age})} disabled={blocked} language={language}/>
          <VoiceChoice label={tr('음색','Tone')} options={voiceTypes} value={reference?null:settings.voice_type} onChange={voice_type=>changeIdentity({voice_type})} disabled={blocked} language={language}/>
</div>
            <button className="secondary speech-make" type="button" disabled={blocked || queueActive || queuePending || !ready} onClick={() => void generate('voice')}><Plus size={16}/>{tr('목소리 만들기','Make a voice')}</button>
            {voices.some(voice => voice.label !== '참고 목소리') && <button className="secondary" type="button" disabled={busy || blocked} onClick={() => clearVoices('generated')}><Trash2 size={14}/>{tr('전체 삭제','Delete all')}</button>}
            <div className="speech-voices">{ordered(voices.filter(voice => voice.label !== '참고 목소리')).map(voice => voiceCard(voice,'candidate'))}</div>
          </>}
          {voiceTab === 'reference' && <>
            <input type="file" hidden ref={fileInput} accept=".wav,.mp3,.flac" onChange={event => { const file=event.currentTarget.files?.[0];event.currentTarget.value='';if(file)void importReference(file) }}/>
            <button className="secondary speech-make" type="button" disabled={blocked || !ready} onClick={() => fileInput.current?.click()}><Upload size={15}/>{uploading ? tr('가져오는 중…','Importing…') : tr('음성 추가','Add audio')}</button>
            {voices.some(voice => voice.label === '참고 목소리') && <button className="secondary" type="button" disabled={busy || blocked} onClick={() => clearVoices('reference')}><Trash2 size={14}/>{tr('전체 삭제','Delete all')}</button>}
            <div className="speech-voices">{ordered(voices.filter(voice => voice.label === '참고 목소리')).map(voice => voiceCard(voice,'candidate'))}</div>
            {reference && <div className="speech-reference-text"><label htmlFor={styleId+'-transcript'}>{tr('참고 음성의 대사 (선택)','Reference transcript (optional)')}</label>
              <textarea id={styleId+'-transcript'} value={transcript} maxLength={4000} onChange={event => setTranscript(event.target.value)} placeholder={tr('이 음성에서 실제로 말한 대사','Exact words spoken in this clip')}/>
              <button className="secondary" type="button" disabled={blocked || busy || transcript === (reference.transcript || '')} onClick={() => void manage(`/tts/voices/${reference.id}/transcript`, {text:transcript}, 'PUT')}><Check size={15}/>{tr('적용','Apply')}</button></div>}
          </>}
        </div>
      </section>
    </>} right={
      <section className="speech-panel speech-results">
        <h2>{tr('생성 결과', 'Generated audio')}<button className="secondary speech-heading-action" type="button" disabled={busy || blocked || !clips.length} onClick={() => deleteResults()}><Trash2 size={14}/>{tr('전체 삭제','Delete all')}</button></h2>
        {clips.length === 0 ? <p className="speech-empty">{tr('생성된 음성이 없습니다.', 'No audio yet.')}</p> : <ul>
          {ordered(clips).map(clip => {
            const voice = voicesById.get(clip.voice_id)
            const voiceSelected = !!voice && selectedId === voice.id
            const useLabel = tr('이 목소리로 생성', 'Use this voice for speech')
            return <li key={clip.id} data-clip-id={clip.id}>
              <SpeechName name={clip.name || clip.text} label={tr('파일 이름','File name')} english={english} disabled={blocked} onSave={async name=>{
                const updated=await api<Clip>(`${projectPath}/results/${encodeURIComponent(clip.id)}/name`,{name},'PUT')
                setClips(current=>current.map(row=>row.id===updated.id?updated:row))
              }}/>
              <audio controls preload="none" src={speechAudioUrl(clip.id)} aria-label={tr('생성 음성 재생', 'Play generated audio')} onPlay={event => {
                  const audio = event.currentTarget
                  if (!visible) { audio.pause(); return }
                  playExclusive(audio)
                  setPlaying('')
                }}/>
              <div className="speech-result-footer">
              <div className="speech-result-actions">
                {desktop?.saveSpeech
                  ? <button className="secondary" type="button" disabled={savingAudio} onClick={() => void saveAudio(clip.id)}><Download size={16}/>{tr('저장', 'Save')}</button>
                  : <a className="secondary" href={speechAudioUrl(clip.id, true)} download><Download size={16}/>{tr('저장', 'Save')}</a>}
                <button className="icon-button" type="button" disabled={busy || blocked || !ready} aria-label={tr('다시 생성','Regenerate')} title={tr('다시 생성','Regenerate')} onClick={() => void enqueue(true,clip)}><Shuffle size={16}/></button>
                <button className="icon-button" type="button" disabled={busy || blocked} aria-label={tr('결과 삭제','Delete result')} title={tr('결과 삭제','Delete result')} onClick={() => deleteResults(clip.id)}><Trash2 size={16}/></button>
                {desktop?.showSpeech && <button className="icon-button" type="button" onClick={() => void showAudio(clip.id)} aria-label={showFolder} title={showFolder}><FolderOpen size={17}/></button>}
              </div>
              {voice && <div className="speech-result-voice">
                <button className="secondary" type="button" aria-label={`${useLabel} · ${voiceLabel(voice)}`} aria-pressed={voiceSelected} title={`${useLabel} · ${voiceLabel(voice)}`} disabled={blocked} onClick={() => selectVoice(voice.id)}>
                  {voiceSelected ? <Check size={15} aria-hidden="true"/> : <AudioLines size={15} aria-hidden="true"/>}<span>{voiceLabel(voice)}</span>
                </button>
                {favoriteButton(voice)}
              </div>}
              </div>
            </li>
          })}
        </ul>}
      </section>
    }/>
    {queueFilter && <SpeechQueue queue={queue} clips={clips} filter={queueFilter} english={english} blocked={blocked || !ready} pendingAction={managing || queuePending || !queueLoaded} error={error || queue.error}
      onFilter={setQueueFilter} onClose={() => setQueueFilter(null)} onLoad={loadQueueItem} onStart={ids => void queueAction('start', ids)} onStop={() => void queueAction('stop')} onRemove={id => void queueAction('remove', [id])} onClear={() => clearQueue(queueFilter)} onRemoveOutput={id => clearQueue('completed',id)}/>}
  </section>
}
