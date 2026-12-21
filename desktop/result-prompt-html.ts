export interface ResultPrompt {
  filename:string
  prompt:string|null
  negative_prompt:string|null
  prompt_source:'job'|'metadata'|'missing'
  continued:boolean
  generation?:GenerationSettings
}

type Size = [number,number]
interface GenerationSettings {
  model?:string; preset?:string; ratio?:string; ratio_basis?:string; source_size_explicit?:boolean
  stage1_size?:Size; final_size?:Size; target_mp?:number; actual_stage1_mp?:number
  requested_seconds?:number; output_seconds?:number; added_seconds?:number
  fps?:number; frame_count?:number; segment_frames?:number; generation_seconds?:number
  upscale?:number; sampler?:string; scheduler?:string; first_pass_steps?:number; refine_steps?:number
  seed?:string; randomize_seed?:boolean; reference_count?:number; audio_reference_count?:number
  audio_sample_rate?:number; source_audio_referenced?:boolean; start_image?:string; end_image?:string
  image_condition_strength?:number; image_interpolation?:string
  reference_auto_offset?:number; character_short_edge?:number; background_short_edge?:number; prop_short_edge?:number
  references?:{index:number; name?:string; role?:string; original?:Size; prepared?:Size}[]
}

type Translation = (k:string,e:string)=>string

function escape(value:string){return value.replace(/[&<>"']/g,character=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[character]!))}

export function resultPromptTitle(value:ResultPrompt,language:'ko'|'en'){
  if(value.generation!==undefined)return language==='ko'?'생성값':'Generation settings'
  return language==='ko'?'생성 프롬프트':'Generation prompt'
}

function generationHtml(value:GenerationSettings,text:Translation,continued:boolean){
  const num=(amount:number|undefined,unit='')=>typeof amount==='number'&&Number.isFinite(amount)
    ? `${Number(amount.toFixed(3))}${unit}`:undefined
  const size=(dimensions:Size|undefined)=>dimensions?.join(' × ')
  const yesNo=(enabled:boolean|undefined)=>enabled===undefined?undefined:enabled?text('예','Yes'):text('아니요','No')
  const seconds=(amount:number|undefined)=>num(amount,text('초',' s'))
  const photoCount=(amount:number|undefined)=>num(amount,text('장',''))
  const modelNames:Record<string,string>={'minimax-h3':'MiniMax H3','ltx-2.3':'LTX 2.3'}
  const rows:[string,string|undefined][]=[
    [text('영상 모델','Video model'),value.model?(Object.hasOwn(modelNames,value.model)?modelNames[value.model]:value.model):undefined],
    [text('기준 해상도','Resolution preset'),value.preset],
    [text('선택한 화면 비율','Selected aspect ratio'),value.ratio],
    [text('크기 계산 기준','Size calculation basis'),value.ratio_basis==='image'?text('사진 비율','Image aspect ratio'):
      value.ratio_basis==='video'?text('선택한 영상 비율','Selected video aspect ratio'):value.ratio_basis],
    [text('사진 원본 크기 사용','Use original image size'),value.source_size_explicit?yesNo(true):undefined],
    [text('중간 생성 크기','First-pass dimensions'),size(value.stage1_size)],
    [text('최종 완성 크기','Final dimensions'),size(value.final_size)],
    [text('중간 생성 목표 화소','Target first-pass megapixels'),num(value.target_mp,' MP')],
    [text('중간 생성 실제 화소','Actual first-pass megapixels'),num(value.actual_stage1_mp,' MP')],
    [continued?text('추가 요청 길이','Requested added duration'):text('요청한 영상 길이','Requested duration'),seconds(value.requested_seconds)],
    [text('최종 영상 길이','Final video duration'),seconds(value.output_seconds)],
    [text('추가된 구간 길이','Added segment duration'),seconds(value.added_seconds)],
    [text('프레임 속도','Frame rate'),num(value.fps,' fps')],
    [text('최종 프레임 수','Final frame count'),num(value.frame_count)],
    [text('추가 구간 프레임 수','Segment frame count'),num(value.segment_frames)],
    [text('총 생성시간','Total generation time'),seconds(value.generation_seconds)],
    [text('업스케일 배율','Upscale factor'),num(value.upscale,'×')],
    [text('샘플러','Sampler'),value.sampler],
    [text('스케줄러','Scheduler'),value.scheduler],
    [text('1단계 계산 횟수','First-pass steps'),num(value.first_pass_steps)],
    [text('2단계 보정 횟수','Refinement steps'),num(value.refine_steps)],
    [text('시드','Seed'),value.seed],
    [text('시드 방식','Seed mode'),value.randomize_seed===undefined?undefined:value.randomize_seed?text('무작위','Randomized'):text('고정','Fixed')],
    [text('레퍼런스 사진 수','Reference image count'),photoCount(value.reference_count)],
    [text('참조 음성 수','Audio reference count'),num(value.audio_reference_count,text('개',''))],
    [text('음성 샘플링 속도','Audio sample rate'),num(value.audio_sample_rate,' Hz')],
    [text('원본 영상의 음성 참조','Original audio referenced'),yesNo(value.source_audio_referenced)],
    [text('시작 사진','Start image'),value.start_image],
    [text('끝 사진','End image'),value.end_image],
    [text('사진 적용 강도','Image conditioning strength'),num(value.image_condition_strength)],
    [text('사진 보간 방식','Image interpolation'),value.image_interpolation],
    [text('자동 크기 전체 조절','Automatic reference size adjustment'),num(value.reference_auto_offset,' px')],
    [text('캐릭터·의상 짧은 변','Character and outfit short edge'),num(value.character_short_edge,' px')],
    [text('배경 사진 짧은 변','Background short edge'),num(value.background_short_edge,' px')],
    [text('소품 사진 짧은 변','Prop short edge'),num(value.prop_short_edge,' px')],
  ]
  const settings=rows.filter(([,setting])=>setting!==undefined)
    .map(([label,setting])=>`<div><dt>${escape(label)}</dt><dd>${escape(setting!)}</dd></div>`).join('')
  const roles:Record<string,string>={character:text('캐릭터·의상','Character and outfit'),scene:text('배경','Background'),
    prop:text('소품','Prop'),general:text('일반','General'),face:text('얼굴','Face')}
  const photos=(value.references??[]).map(photo=>{
    const role=photo.role&&Object.hasOwn(roles,photo.role)?roles[photo.role]:undefined
    const columns=[`<Picture ${photo.index}>${photo.name?' '+photo.name:''}`,role,size(photo.original),size(photo.prepared)]
    return `<tr>${columns.map(column=>`<td>${escape(column??'—')}</td>`).join('')}</tr>`
  }).join('')
  const headers=[text('사진','Image'),text('종류','Role'),text('원본 크기','Original size'),text('생성 입력 크기','Input size')]
  return `<section aria-labelledby="generation-settings"><h2 id="generation-settings">${text('영상 생성 설정','Video generation settings')}</h2>${
    settings?`<dl class="settings">${settings}</dl>`:''}${
    photos?`<div class="reference-table"><table><caption>${text('레퍼런스 사진','Reference images')}</caption><thead><tr>${headers.map(label=>`<th scope="col">${escape(label)}</th>`).join('')}</tr></thead><tbody>${photos}</tbody></table></div>`:''}${
    settings||photos?'':`<p class="missing">${text('이 영상에 저장된 생성 설정이 없습니다.','No generation settings were saved for this video.')}</p>`}</section>`
}

export function resultPromptHtml(value:ResultPrompt,language:'ko'|'en',theme:'light'|'dark'){
  const ko=language==='ko',text=(k:string,e:string)=>ko?k:e
  const title=resultPromptTitle(value,language)
  const missing=text('생성 당시 프롬프트 기록이 없습니다.','No saved generation prompt is available.')
  const none=text('기록 없음','No saved record')
  const section=(kind:'positive'|'negative',title:string,body:string|null)=>`<section><div class="section-heading"><h2>${escape(title)}</h2><button type="button" data-copy="${kind}" data-copy-label="${text('복사','Copy')}" data-copied-label="${text('복사됨','Copied')}" data-copy-error="${text('다시 시도','Try again')}" aria-label="${escape(title+' '+text('복사','Copy'))}" title="${escape(title+' '+text('복사','Copy'))}"${body===null||body.length===0?' disabled':''}>${text('복사','Copy')}</button></div>${body===null?`<p class="missing">${escape(none)}</p>`:`<pre>${escape(body)||escape(text('비어 있음','Empty'))}</pre>`}</section>`
  return `<!doctype html><html lang="${language}" data-theme="${theme}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"><title>${escape(title)}</title><style>
  :root{color-scheme:light;font-family:"Segoe UI","Malgun Gothic",sans-serif;color:#263044;background:#f7f8fc}html[data-theme=dark]{color-scheme:dark;color:#e1e5ef;background:#171b26}*{box-sizing:border-box}body{margin:0;padding:26px;line-height:1.6}header{border-bottom:1px solid #8894ac44;padding-bottom:16px}h1{font-size:18px;margin:0 0 6px}h2{font-size:12px;font-weight:600;color:#8396d8;margin:0 0 9px}.filename{font-size:12px;overflow-wrap:anywhere;margin:0;color:#8894ac}section{margin-top:22px}pre{font:13px/1.8 "Segoe UI","Malgun Gothic",sans-serif;white-space:pre-wrap;overflow-wrap:anywhere;margin:0;padding:16px;border:1px solid #8894ac44;border-radius:9px;background:#fff}html[data-theme=dark] pre{background:#202635}.missing,.note{font-size:13px;color:#8995ac}.note{margin:18px 0 0}.missing{padding:16px;border:1px dashed #8894ac55;border-radius:9px}footer{font-size:11px;color:#8995ac;margin:26px 0 0}
  .section-heading{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:9px}.section-heading h2{margin:0}.section-heading button{font:12px "Segoe UI","Malgun Gothic",sans-serif;color:inherit;background:transparent;border:1px solid #8894ac66;border-radius:6px;min-width:62px;min-height:30px;padding:5px 10px;cursor:pointer}.section-heading button:hover:not(:disabled){background:#8396d822}.section-heading button:focus-visible{outline:2px solid #8396d8;outline-offset:3px}.section-heading button:disabled{opacity:.4;cursor:default}
  .settings{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:0 20px;margin:0;padding:3px 14px;border:1px solid #8894ac44;border-radius:9px}.settings>div{display:flex;justify-content:space-between;align-items:baseline;gap:12px;border-bottom:1px solid #8894ac33;padding:7px 0;font-size:12px}.settings dt{color:#506383}.settings dd{margin:0;text-align:right;overflow-wrap:anywhere;font-variant-numeric:tabular-nums}.reference-table{overflow-x:auto;margin-top:13px}table{width:100%;border-collapse:collapse;font-size:12px}caption{text-align:left;font-weight:600;margin-bottom:4px}th,td{border-bottom:1px solid #8894ac44;text-align:left;padding:6px 8px}th{color:#506383;font-weight:600}td:first-child{overflow-wrap:anywhere}td:nth-child(n+3){white-space:nowrap}html[data-theme=dark] :is(.settings dt,th){color:#aab7d0}@media(max-width:570px){body{padding:18px}.settings{grid-template-columns:minmax(0,1fr)}}
  </style></head><body><header><h1>${escape(title)}</h1><p class="filename">${escape(value.filename)}</p></header>${value.continued?`<p class="note">${escape(value.generation?text('프롬프트와 생성 설정은 이어서 만든 구간의 기록입니다.','The prompt and generation settings are for the added segment.'):text('이어서 생성한 추가 구간의 프롬프트입니다.','This prompt was used for the added continuation segment.'))}</p>`:''}${value.generation?generationHtml(value.generation,text,value.continued):''}${value.prompt===null?`<p class="missing">${escape(missing)}</p>`:section('positive',text('긍정 프롬프트','Positive prompt'),value.prompt)}${section('negative',text('부정 프롬프트','Negative prompt'),value.negative_prompt)}<footer>${escape(text('생성 당시 저장된 기록입니다.','Saved generation record.'))}</footer></body></html>`
}
