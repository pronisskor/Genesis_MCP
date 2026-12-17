import { t } from './i18n'
export function shouldSendChat(event:{key:string;shiftKey?:boolean;isComposing?:boolean;keyCode?:number;repeat?:boolean}):boolean{
  return event.key==='Enter'&&!event.shiftKey&&!event.isComposing&&event.keyCode!==229&&!event.repeat
}
export const actionLabels:Record<string,string>={continue_video:'이어서 만들기 시작',list_cut:'컷 자료 목록 확인',read_cut:'컷 자료 확인',import_cut_result:'컷 원본 추가',set_cut_script:'참고 대본 등록',update_cut_edit:'컷 구간 수정',run_cut:'컷 편집 실행',get_state:'현재 상태 확인',get_capabilities:'앱 기능 확인',list_references:'레퍼런스 목록 확인',save_reference_folder:'레퍼런스 폴더 저장',organize_references:'레퍼런스 폴더 정리',set_reference_sort:'레퍼런스 정렬 변경',remove_reference:'레퍼런스 목록 삭제',remember_work:'작업 기억 보관',read_history:'대화 원문 확인',read_material:'제작 자료 확인',add_material_items:'자료에서 목록 추가',set_draft:'생성 입력 적용',add_item:'목록 추가',update_item:'목록 수정',remove_item:'목록 삭제',reorder_items:'순서 변경',start_queue:'목록 생성 시작',stop_queue:'목록 중지',generate:'생성 시작',cancel_generation:'생성 취소',import_result:'결과 사진 연결',set_output_directory:'기본 저장 폴더 변경',save_results:'결과 저장'}
export function actionSummary(content:string):string{
  try{if(JSON.parse(content).result?.select_document)return t('확인할 문서를 선택해야 합니다.')}catch{/* Not a material selection receipt. */}
  try{const value=JSON.parse(content);if(value.ok&&typeof value.result?.document_pages_read==='number')return t('제작 자료 {count}페이지를 확인했습니다.',{count:value.result.document_pages_read})}catch{/* Original receipts remain readable below. */}
  try{const value=JSON.parse(content),r=value.result;if(value.ok&&typeof r?.moved_count==='number')return t('{count}장의 레퍼런스를 정리했습니다.',{count:r.moved_count});if(value.ok&&r?.capabilities)return t('앱 기능과 에이전트 연결 상태를 확인했습니다.')}catch{/* Fall through to the existing receipt/error handling. */}
  try{const value=JSON.parse(content);if(value.state==='requested')return t('작업 요청은 기록됐습니다. 실제 상태를 확인하세요.');if(!value.ok)return value.error||t('작업 실패');const r=value.result||{};return r.work_saved?t('합의한 작업 내용을 보관했습니다.'):r.documents?t('제작 자료 원문을 확인했습니다.'):r.added_ids?t('{count}개를 생성대기에 추가했습니다.',{count:r.added_ids.length}):r.messages?t('원래 대화를 확인했습니다.'):r.submitted_job?t(r.operation?'컷 작업 요청을 접수했습니다.':'생성 요청을 접수했습니다.'):r.added_id?t('생성대기에 추가했습니다.'):r.reference?t('사진 {reference}를 연결했습니다.',{reference:r.reference}):r.state==='running'?t('순서대로 생성 중입니다.'):r.state==='stopping'?t('현재 작업을 정리 중입니다.'):t('처리했습니다.')}catch{return t('작업 결과를 확인하세요.')}
}
export function chatConnectionLabel(connection:{provider:string;status:string},_last?:{role:string;provider:string},_busy=false){
  return connection.status==='verified'?t('연결됨'):t('꺼짐')
}
export function chatAtBottom(view:{scrollHeight:number;scrollTop:number;clientHeight:number}){
  return view.scrollHeight-view.scrollTop-view.clientHeight<=48
}
export function generationBadges(message:{generation_targets?:{kind:'image'|'video';model_id:string;model_label:string}[]}):string[]{
  return (message.generation_targets||[]).map(target=>`${target.kind==='image'?'Image':'Video'} ${target.model_label}`)
}
export function visibleChatMessages<T extends {role:string;turn_id?:string;action?:string|null;ok?:boolean|null;content?:string;materials?:string[]}>(messages:T[]):T[]{
  const answered=new Set(messages.filter(m=>m.role==='assistant'&&m.content?.trim()&&m.turn_id).map(m=>m.turn_id))
  const attached=new Set<string>(),shownReads=new Set<string>(),pages=new Map<string,Set<string>>()
  function readPages(message:T):string[]{
    if(message.role!=='action'||message.action!=='read_material'||message.ok!==true)return []
    try{const result=JSON.parse(message.content||'{}').result
      if(result?.select_document)return []
      return (result?.documents||[]).filter((d:{text?:string;offset?:number})=>typeof d.text==='string'&&d.text.length>0&&Number.isInteger(d.offset)&&(d.offset??-1)>=0).map((d:{id:string;offset:number})=>`${d.id}:${d.offset}`)
    }catch{return []}
  }
  for(const m of messages)if(m.turn_id)for(const page of readPages(m)){if(!pages.has(m.turn_id))pages.set(m.turn_id,new Set());pages.get(m.turn_id)!.add(page)}
  return messages.flatMap(message=>{
    if(message.role==='user'){
      const materials=(message.materials||[]).filter(id=>{if(attached.has(id))return false;attached.add(id);return true})
      return [{...message,materials}]
    }
    if(message.role!=='action')return [message]
    if(message.action==='remember_work')return []
    if(message.action==='add_material_items'&&message.ok===false&&answered.has(message.turn_id))return []
    if(message.turn_id&&readPages(message).length){
      if(shownReads.has(message.turn_id))return []
      shownReads.add(message.turn_id)
      return [{...message,content:JSON.stringify({ok:true,result:{document_pages_read:pages.get(message.turn_id)?.size}})}]
    }
    return [message]
  })
}
