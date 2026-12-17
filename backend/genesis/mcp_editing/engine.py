import json
import os
from pathlib import Path
import subprocess
import time
from pydantic import BaseModel, ConfigDict
from genesis.contracts.requests import GeneratedArtifact
from ltx_py_engine.contracts.engine_adapter_types import EngineCancelled
from .composition import stage

class RenderRequest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    project_id:str
    edit_id:str
    revision:int

class HyperFrames:
    def __init__(self, store, root):self.store,self.root=store,Path(root)
    def tools(self):
        file=self.root/'mcp'/'hyperframes-toolchain.json'
        if not file.is_file():return None
        value=json.loads(file.read_text(encoding='utf-8'))
        if value.get('version')!='0.10.46':return None
        if any(not Path(value.get(key,'')).is_file() for key in ('node','cli','browser','ffmpeg','ffprobe')):return None
        return value
    def status(self):
        return {'ready':bool(self.tools()),'version':'0.10.46','setup_feature':'hyperframes','asr':{'ready':False,'reason':'검증된 Windows 한국어 인식 도구를 선택 설치한 뒤 사용할 수 있습니다.','supported_imports':['srt','vtt','whisper-json']}}
    def environment(self, tools):
        profile=self.root/'mcp'/'hyperframes-profile'
        for name in ('config','roaming','local','cache'):(profile/name).mkdir(parents=True,exist_ok=True)
        # Child-only isolated profile, not the user's shell or global HyperFrames settings.
        return {**os.environ,'HOME':str(profile),'USERPROFILE':str(profile),'APPDATA':str(profile/'roaming'),'LOCALAPPDATA':str(profile/'local'),'XDG_CACHE_HOME':str(profile/'cache'),
            'HYPERFRAMES_CONFIG_DIR':str(profile/'config'),'HYPERFRAMES_BROWSER_PATH':tools['browser'],
            'HYPERFRAMES_FFMPEG_PATH':tools['ffmpeg'],'HYPERFRAMES_FFPROBE_PATH':tools['ffprobe'],
            'HYPERFRAMES_NO_ORPHAN_CLEANUP':'1','HYPERFRAMES_NO_TELEMETRY':'1','DO_NOT_TRACK':'1',
            'HYPERFRAMES_PREVIEW_HOST':'127.0.0.1','PRODUCER_RESTRICT_PAGE_NETWORK':'1','HYPERFRAMES_CHROME_SANDBOX':'1','CI':'1'}
    def run(self, args, folder, cancelled=lambda:False, timeout=600):
        tools=self.tools()
        if not tools:raise ValueError('NEEDS_SETUP')
        log=Path(folder)/('hyperframes-'+args[0]+'.log')
        with log.open('wb') as output:
            child=subprocess.Popen([tools['node'],tools['cli'],*map(str,args)],cwd=folder,env=self.environment(tools),stdout=output,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
            deadline=time.monotonic()+timeout
            try:
                while child.poll() is None:
                    if cancelled():raise EngineCancelled()
                    if time.monotonic()>deadline:raise ValueError('편집 도구 응답 시간이 초과됐습니다.')
                    time.sleep(.05)
                if child.returncode:
                    output.flush()
                    import shutil
                    retained=self.root/'logs'/'mcp-editing';retained.mkdir(parents=True,exist_ok=True)
                    shutil.copyfile(log,retained/(Path(folder).parent.name+'-'+args[0]+'.log'))
                    raise ValueError('HyperFrames '+args[0]+' 실패. 앱의 편집 로그를 확인하세요.')
            finally:
                if child.poll() is None:
                    if os.name=='nt':subprocess.run(['taskkill.exe','/PID',str(child.pid),'/T','/F'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW,check=False)
                    else:child.terminate()
                    child.wait(timeout=20)
                # check/render can retain a managed preview after the CLI exits.
                # Stop only this exact owned composition; never --kill-all.
                if args[0] in {'check','render'}:
                    stopped=subprocess.run([tools['node'],tools['cli'],'preview',str(folder),'--stop','--json'],cwd=self.root,env=self.environment(tools),stdout=subprocess.PIPE,stderr=subprocess.PIPE,creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0,timeout=30)
                    if stopped.returncode:raise ValueError('편집 미리보기 프로세스 정리에 실패했습니다.')
        return log
    def generate(self, request, emit, cancelled, workspace):
        plan=self.store.get(request.project_id,request.edit_id,request.revision)
        self.store.validate_assets(plan)
        folder=stage(self.store,plan,workspace/'composition',request.edit_id)
        emit({'phase':'editing_validate','progress':.03})
        self.run(['check',folder,'--json','--samples','2','--no-craft','--no-browser-gpu','--budget','90s'],folder,cancelled,120)
        if cancelled():raise EngineCancelled()
        emit({'phase':'editing_render','progress':.1})
        output=workspace/'edited.mp4'
        self.run(['render',folder,'--output',output,'--fps',str(plan.fps),'--workers','1','--no-browser-gpu','--low-memory-mode','--no-best-effort','--refuse-outside-files','--json'],folder,cancelled,1800)
        from genesis.upscale.media import inspect_media
        info=inspect_media(output)
        if abs(info.duration-plan.duration)>max(.15,2/plan.fps) or (info.width,info.height)!=(plan.viewport.width,plan.viewport.height):raise ValueError('편집 출력 길이·해상도 검증에 실패했습니다.')
        return [GeneratedArtifact(path=output,media_type='video/mp4',metadata={'engine':'hyperframes','engine_version':'0.10.46','edit_id':request.edit_id,'revision':plan.revision,'name':plan.output.name+'.mp4','duration':info.duration,'width':info.width,'height':info.height,'fps':info.fps,'has_audio':info.has_audio,'requested_duration':plan.duration})]
