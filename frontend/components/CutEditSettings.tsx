import {t} from '../lib/i18n'
import type {CutInventory,CutRequest} from '../lib/cut-edit'
export function CutEditSettings({value,inventory,disabled,onChange}:{value:CutRequest;inventory:CutInventory;disabled:boolean;onChange:(v:CutRequest)=>void}){
  const change=(patch:Partial<CutRequest>)=>onChange({...value,...patch})
  return <div className="cut-settings">
    <div className="cut-presets" role="group" aria-label={t('편집 용도')}>
      <button className={value.preset==='shorts'?'selected':''} disabled={disabled} onClick={()=>change({preset:'shorts',aspect:null})}>{t('쇼츠용')}<small>{t('세로 화면 · 빠른 흐름')}</small></button>
      <button className={value.preset==='longform'?'selected':''} disabled={disabled} onClick={()=>change({preset:'longform',aspect:null})}>{t('롱폼용')}<small>{t('원본 화면 · 자연스러운 쉼')}</small></button>
    </div>
    <label className="cut-field">{t('화면 비율')}<select aria-label={t('컷 화면 비율')} disabled={disabled} value={value.aspect||''} onChange={e=>change({aspect:(e.target.value||null) as CutRequest['aspect']})}><option value="">{value.preset==='shorts'?t('기본 · 9:16'):t('기본 · 원본 비율')}</option><option value="original">{t('원본 비율')}</option><option value="9:16">9:16</option><option value="16:9">16:9</option><option value="1:1">1:1</option></select></label>
    <label className="cut-field">{t('해상도')}<select aria-label={t('컷 해상도')} disabled={disabled} value={value.resolution||'original'} onChange={e=>change({resolution:e.target.value as CutRequest['resolution']})}><option value="original">{t('원본 기준')}</option><option value="540p">540p</option><option value="720p">720p</option><option value="1080p">1080p</option></select></label>
    <p className="muted cut-help">{t('원본 전체가 보이도록 맞춥니다. 영상 길이를 제한하거나 결과를 강제로 나누지 않습니다.')}</p>
    <label className="stacked-label">{t('참고 대본')}<select aria-label={t('컷 참고 대본')} disabled={disabled} value={value.script_id||''} onChange={e=>change({script_id:e.target.value||null})}><option value="">{t('대본 없이 분석')}</option>{inventory.scripts.map(s=><option key={s.id} value={s.id}>{s.name} · {s.characters.toLocaleString()}{t('자')}</option>)}</select></label>
  </div>
}
