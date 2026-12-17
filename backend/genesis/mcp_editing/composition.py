"""Host-authored HTML only. Every dynamic string is escaped; assets are local copies."""
import html
import json
from pathlib import Path
import shutil
import hashlib

PREVIEW_SCRIPT = """if(new URL(location.href).searchParams.get('preview')==='1'){
const nodes=[...document.querySelectorAll('[data-start]')].filter(n=>n.id!=='root');
const token=new URL(location.href).searchParams.get('token');
for(const n of document.querySelectorAll('[src]')){const u=new URL(n.getAttribute('src'),location.href);if(token)u.searchParams.set('token',token);n.src=u.href;}
const root=document.getElementById('root'),duration=Number(root.dataset.duration);let playing=false,time=0,last=0;
const bar=document.createElement('div');bar.id='preview-controls';bar.innerHTML='<button type="button">재생 / 일시정지</button><input aria-label="재생 위치" type="range" min="0" step="0.01"><output></output>';
document.body.append(bar);const slider=bar.querySelector('input');slider.max=String(duration);
function seek(t){time=Math.max(0,Math.min(duration,t));for(const n of nodes){const start=Number(n.dataset.start),end=start+Number(n.dataset.duration),on=time>=start&&time<end;n.style.visibility=on?'visible':'hidden';if(n.tagName==='VIDEO'||n.tagName==='AUDIO'){const target=Math.max(0,time-start+Number(n.dataset.mediaStart||0));if(on&&Math.abs(n.currentTime-target)>.18)n.currentTime=target;n.volume=Math.min(1,Number(n.dataset.volume??1));if(on&&playing)n.play().catch(()=>{});else n.pause();}}slider.value=String(time);bar.querySelector('output').textContent=time.toFixed(2)+' / '+duration.toFixed(2)+'초';}
bar.querySelector('button').onclick=()=>{playing=!playing;last=performance.now();seek(time>=duration?0:time);};slider.oninput=()=>seek(Number(slider.value));
function frame(now){if(playing){seek(time+(now-last)/1000);if(time>=duration)playing=false;}last=now;requestAnimationFrame(frame);}seek(0);requestAnimationFrame(frame);
}"""

def composition(plan, assets, audio=None):
    esc=lambda value:html.escape(str(value),quote=True)
    rows=[]
    for n,clip in enumerate(plan.clips):
        source=assets[clip.asset_id];tag='img' if Path(source).suffix.lower() in {'.png','.jpg','.jpeg','.webp','.bmp'} else 'video'
        sound='data-has-audio="true"' if (audio or {}).get(clip.asset_id,False) else 'muted'
        rows.append(f'<{tag} id="{esc(clip.id)}" class="clip" src="{esc(source)}" data-start="{clip.timeline_start}" data-duration="{clip.out-clip.in_}" data-media-start="{clip.in_}" data-track-index="0" data-volume="{clip.volume}" style="object-fit:{clip.layout};z-index:{n}"'+(f' {sound} playsinline preload="auto"></video>' if tag=='video' else '>'))
    for n,row in enumerate(plan.music):
        rows.append(f'<audio id="music-{n}" src="{esc(assets[row.asset_id])}" data-start="{row.timeline_start}" data-duration="{row.out-row.in_}" data-media-start="{row.in_}" data-volume="{row.volume}" data-track-index="1"></audio>')
    for row in plan.captions:
        rows.append(f'<div id="{esc(row.id)}" class="clip caption" data-start="{row.start}" data-duration="{row.end-row.start}" data-track-index="2">{esc(row.text)}</div>')
    return f'''<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width={plan.viewport.width},height={plan.viewport.height}">
<style>html,body{{margin:0;background:#10131b;color:#fff;font-family:"Malgun Gothic",sans-serif}}#root{{position:relative;width:{plan.viewport.width}px;height:{plan.viewport.height}px;overflow:hidden;background:#000;isolation:isolate}}.clip{{position:absolute;inset:0;width:100%;height:100%}}.caption{{display:flex;align-items:flex-end;justify-content:center;box-sizing:border-box;padding:0 5% 5%;height:100%;font-size:{max(18,plan.viewport.height//22)}px;font-weight:700;text-align:center;white-space:pre-wrap;text-shadow:0 2px 5px #000;z-index:1000;pointer-events:none}}</style></head><body><div id="root" data-composition-id="main" data-no-timeline data-start="0" data-duration="{plan.duration}" data-width="{plan.viewport.width}" data-height="{plan.viewport.height}" data-fps="{plan.fps}">{''.join(rows)}</div></body></html>'''

def stage(store, plan, folder, edit_id):
    folder=Path(folder);(folder/'assets').mkdir(parents=True,exist_ok=True)
    assets={};audio={}
    provenance=store.edit_folder(plan.project_id,edit_id)/'versions'/str(plan.revision)/'assets.json'
    for row in json.loads(provenance.read_text(encoding='utf-8')):
        source=store.assets.resolve(plan.project_id,row['asset_id'])
        target=folder/row['file']
        shutil.copyfile(source,target)
        with target.open('rb') as handle:digest=hashlib.file_digest(handle,'sha256').hexdigest()
        if digest!=row['sha256'] or target.stat().st_size!=row['size_bytes']:raise ValueError('편집안 저장 이후 자료가 변경됐습니다. 새 버전으로 저장하세요.')
        assets[row['asset_id']]=row['file'];audio[row['asset_id']]=row['has_audio']
    (folder/'index.html').write_text(composition(plan,assets,audio),encoding='utf-8')
    (folder/'hyperframes.json').write_text(json.dumps({'width':plan.viewport.width,'height':plan.viewport.height,'fps':plan.fps}),encoding='utf-8')
    return folder
