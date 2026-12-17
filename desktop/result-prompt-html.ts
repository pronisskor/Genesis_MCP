export interface ResultPrompt {
  filename:string
  prompt:string|null
  negative_prompt:string|null
  prompt_source:'job'|'metadata'|'missing'
  continued:boolean
}

function escape(value:string){return value.replace(/[&<>"']/g,character=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[character]!))}

export function resultPromptHtml(value:ResultPrompt,language:'ko'|'en',theme:'light'|'dark'){
  const ko=language==='ko',text=(k:string,e:string)=>ko?k:e
  const missing=text('생성 당시 프롬프트 기록이 없습니다.','No saved generation prompt is available.')
  const none=text('기록 없음','No saved record')
  const section=(kind:'positive'|'negative',title:string,body:string|null)=>`<section><div class="section-heading"><h2>${escape(title)}</h2><button type="button" data-copy="${kind}" data-copy-label="${text('복사','Copy')}" data-copied-label="${text('복사됨','Copied')}" data-copy-error="${text('다시 시도','Try again')}" aria-label="${escape(title+' '+text('복사','Copy'))}" title="${escape(title+' '+text('복사','Copy'))}"${body===null||body.length===0?' disabled':''}>${text('복사','Copy')}</button></div>${body===null?`<p class="missing">${escape(none)}</p>`:`<pre>${escape(body)||escape(text('비어 있음','Empty'))}</pre>`}</section>`
  return `<!doctype html><html lang="${language}" data-theme="${theme}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"><title>${escape(text('생성 프롬프트','Generation prompt'))}</title><style>
  :root{color-scheme:light;font-family:"Segoe UI","Malgun Gothic",sans-serif;color:#263044;background:#f7f8fc}html[data-theme=dark]{color-scheme:dark;color:#e1e5ef;background:#171b26}*{box-sizing:border-box}body{margin:0;padding:26px;line-height:1.6}header{border-bottom:1px solid #8894ac44;padding-bottom:16px}h1{font-size:18px;margin:0 0 6px}h2{font-size:12px;font-weight:600;color:#8396d8;margin:0 0 9px}.filename{font-size:12px;overflow-wrap:anywhere;margin:0;color:#8894ac}section{margin-top:22px}pre{font:13px/1.8 "Segoe UI","Malgun Gothic",sans-serif;white-space:pre-wrap;overflow-wrap:anywhere;margin:0;padding:16px;border:1px solid #8894ac44;border-radius:9px;background:#fff}html[data-theme=dark] pre{background:#202635}.missing,.note{font-size:13px;color:#8995ac}.note{margin:18px 0 0}.missing{padding:16px;border:1px dashed #8894ac55;border-radius:9px}footer{font-size:11px;color:#8995ac;margin:26px 0 0}
  .section-heading{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:9px}.section-heading h2{margin:0}.section-heading button{font:12px "Segoe UI","Malgun Gothic",sans-serif;color:inherit;background:transparent;border:1px solid #8894ac66;border-radius:6px;min-width:62px;min-height:30px;padding:5px 10px;cursor:pointer}.section-heading button:hover:not(:disabled){background:#8396d822}.section-heading button:focus-visible{outline:2px solid #8396d8;outline-offset:3px}.section-heading button:disabled{opacity:.4;cursor:default}
  </style></head><body><header><h1>${escape(text('생성 프롬프트','Generation prompt'))}</h1><p class="filename">${escape(value.filename)}</p></header>${value.continued?`<p class="note">${escape(text('이어서 생성한 추가 구간의 프롬프트입니다.','This prompt was used for the added continuation segment.'))}</p>`:''}${value.prompt===null?`<p class="missing">${escape(missing)}</p>`:section('positive',text('긍정 프롬프트','Positive prompt'),value.prompt)}${section('negative',text('부정 프롬프트','Negative prompt'),value.negative_prompt)}<footer>${escape(text('생성 당시 저장된 기록입니다.','Saved generation record.'))}</footer></body></html>`
}
