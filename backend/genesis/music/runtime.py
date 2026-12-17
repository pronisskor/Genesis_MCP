"""Small parent-side music runner. CUDA lives only in the owned child."""
import importlib.util,json,os,secrets,socket,subprocess,sys,time,urllib.request,urllib.error
from pathlib import Path
from uuid import uuid4
from .graph import MODELS,build

class MusicCancelled(Exception):pass


def configuration(model_root=None,sdk_root=None):
    runtime=Path(sys.executable).resolve().parent
    resources=runtime.parent
    config_file=resources/'music-runtime.json'
    config=json.loads(config_file.read_text(encoding='utf-8')) if config_file.is_file() else {}
    source_root=Path(__file__).resolve().parents[3]
    models=Path(model_root or config.get('root') or source_root/'local-assets/ace-step-1.5/models').resolve()
    sdk=Path(sdk_root or config.get('sdk') or resources.parent.parent/'h3-workflow-engine/build/ComfyUI').resolve()
    return {'runtime':runtime,'models':models,'sdk':sdk}


def health(config):
    missing=[name for name,size in MODELS.items() if not(config['models']/name).is_file() or (config['models']/name).stat().st_size!=size]
    identity=config['runtime']/'generation-runtime.json'
    manifest=json.loads(identity.read_text(encoding='utf-8')) if identity.is_file() else {}
    available=manifest.get('python_version')=='3.13.18' and (config['sdk']/'comfy_extras/nodes_ace.py').is_file()
    return {'ready':available and not missing,'missing':missing,'reason':'' if available and not missing else '노래 생성 모델 또는 실행 파일을 확인해 주세요.'}


class Runner:
    def __init__(self,config,workspace):
        self.config=config;self.workspace=Path(workspace).resolve();self.process=None;self.log=None
        self.opener=urllib.request.build_opener(urllib.request.ProxyHandler({}));self.nonce=secrets.token_hex(24)

    def call(self,route,payload=None,timeout=2):
        request=urllib.request.Request(f'http://127.0.0.1:{self.port}'+route,
            data=None if payload is None else json.dumps(payload).encode(),headers={'Content-Type':'application/json'})
        try:
            with self.opener.open(request,timeout=timeout) as response:
                raw=response.read()
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as e:raise RuntimeError('노래 실행 요청 오류: '+e.read().decode('utf-8','replace')[:1500]) from None

    def stop(self):
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            try:self.process.wait(timeout=8)
            except subprocess.TimeoutExpired:self.process.kill();self.process.wait(timeout=5)
        if self.log:self.log.close();self.log=None

    def run(self,request,cancelled=lambda:False,emit=lambda *a:None,timeout=1800):
        status=health(self.config)
        if not status['ready']:raise ValueError(status['reason'])
        graph=build(request)
        self.workspace.mkdir(parents=True,exist_ok=False)
        for folder in ['input','output','temp','user','cache']:(self.workspace/folder).mkdir()
        (self.workspace/'request.json').write_text(json.dumps(request,ensure_ascii=False),encoding='utf-8')
        (self.workspace/'graph.json').write_text(json.dumps(graph,ensure_ascii=False),encoding='utf-8')
        paths={'minigene_music':{'base_path':str(self.config['models']),'is_default':True,**{n:n for n in ['diffusion_models','text_encoders','vae']}}}
        (self.workspace/'model_paths.json').write_text(json.dumps(paths),encoding='utf-8')
        with socket.socket() as sock:sock.bind(('127.0.0.1',0));self.port=sock.getsockname()[1]
        runtime=self.config['runtime'];sdk=self.config['sdk']
        args=[str(runtime/'python.exe'),'-I','-B','-X','utf8','-u',str(Path(__file__).with_name('bootstrap.py')),
          str(sdk),str(runtime),str(self.workspace/'runtime.json'),self.nonce,'--listen','127.0.0.1','--port',str(self.port),
          '--base-directory',str(self.workspace),'--input-directory',str(self.workspace/'input'),'--output-directory',str(self.workspace/'output'),
          '--temp-directory',str(self.workspace/'temp'),'--user-directory',str(self.workspace/'user'),
          '--extra-model-paths-config',str(self.workspace/'model_paths.json'),'--database-url','sqlite:///'+(self.workspace/'user/comfy.db').as_posix(),
          '--offline','--disable-all-custom-nodes','--disable-auto-launch','--cache-none','--preview-method','none',
          '--lowvram','--disable-pinned-memory','--disable-async-offload','--log-stdout']
        env={k:v for k,v in os.environ.items() if k not in {'PYTHONPATH','PYTHONHOME','PYTORCH_ALLOC_CONF','PYTORCH_CUDA_ALLOC_CONF'}}
        env.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',HF_HUB_DISABLE_TELEMETRY='1',DO_NOT_TRACK='1',PIP_NO_INDEX='1',PYTHONDONTWRITEBYTECODE='1',
            HF_HOME=str(self.workspace/'cache/huggingface'),TORCHINDUCTOR_CACHE_DIR=str(self.workspace/'cache/inductor'),TRITON_CACHE_DIR=str(self.workspace/'cache/triton'))
        self.log=(self.workspace/'engine.log').open('wb')
        started=time.monotonic();emit('preparing',.01);events=None
        try:
            if cancelled():raise MusicCancelled()
            self.process=subprocess.Popen(args,cwd=self.workspace,env=env,stdout=self.log,stderr=self.log,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            while time.monotonic()-started<600:
                if cancelled():raise MusicCancelled()
                if self.process.poll() is not None:raise RuntimeError('노래 실행기를 시작하지 못했습니다. 실행 기록을 확인해 주세요.')
                try:
                    owner=self.call('/minigene/music-owner')
                    if owner!={'pid':self.process.pid,'nonce':self.nonce}:raise RuntimeError('다른 실행기의 연결이어서 작업을 중단했습니다.')
                    break
                except (urllib.error.URLError,TimeoutError,ConnectionError):time.sleep(.3)
            else:raise TimeoutError('노래 실행 준비 시간이 초과됐습니다.')
            client=uuid4().hex
            event_file=runtime.parent/'backend/genesis/video/minimax_h3/ws_client.py'
            spec=importlib.util.spec_from_file_location('genesis_music_events',event_file)
            module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
            events=module.Events(self.port,client)
            response=self.call('/prompt',{'prompt':graph,'client_id':client},timeout=30)
            identity=response['prompt_id'];emit('generating',.08)
            node=None
            while time.monotonic()-started<timeout:
                if cancelled():
                    try:self.call('/interrupt',{})
                    except (OSError,RuntimeError):pass
                    raise MusicCancelled()
                if self.process.poll() is not None:raise RuntimeError('노래 생성 중 실행기가 종료됐습니다.')
                for message in events.poll():
                    data=message.get('data',{})
                    if message.get('type')=='executing':
                        node=data.get('node')
                        stages={'94':('composing',.12),'3':('generating',.35),'18':('decoding',.85),'107':('saving',.94),'109':('saving',.94)}
                        if node in stages:emit(*stages[node])
                    if message.get('type')=='progress' and data.get('max',0)>0:
                        value=min(1,max(0,data['value']/data['max']))
                        emit('composing' if node=='94' else 'generating',.12+.2*value if node=='94' else .35+.45*value)
                entry=self.call('/history/'+identity).get(identity)
                if entry:
                    if entry.get('status',{}).get('status_str')=='error':
                        (self.workspace/'failure.json').write_text(json.dumps(entry,ensure_ascii=False),encoding='utf-8')
                        messages=entry.get('status',{}).get('messages',[])
                        detail=next((m[1].get('exception_message','') for m in messages if m[0]=='execution_error'),'')
                        raise RuntimeError('노래 생성 실패: '+detail[:600])
                    if entry.get('status',{}).get('completed'):break
                time.sleep(.4)
            else:raise TimeoutError('노래 생성 시간이 초과됐습니다.')
            (self.workspace/'history.json').write_text(json.dumps(entry,ensure_ascii=False),encoding='utf-8')
            files={}
            for output in entry.get('outputs',{}).values():
                for value in output.get('audio',[]):
                    file=(self.workspace/'output'/value.get('subfolder','')/value['filename']).resolve()
                    if not file.is_relative_to(self.workspace/'output') or not file.is_file():raise ValueError('잘못된 음악 결과 경로입니다.')
                    files[file.suffix.lstrip('.')]=file
            if not {'flac','mp3'}<=files.keys():raise RuntimeError('음악 결과 파일을 찾지 못했습니다.')
            emit('saving',.95)
            wav=self.workspace/'output/song.wav'
            ffmpeg=next((runtime/'Lib/site-packages/imageio_ffmpeg/binaries').glob('ffmpeg*.exe'))
            result=subprocess.run([str(ffmpeg),'-v','error','-y','-i',str(files['flac']),'-c:a','pcm_s16le',str(wav)],capture_output=True,timeout=45,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            if result.returncode:raise RuntimeError('WAV 저장에 실패했습니다.')
            if cancelled():raise MusicCancelled()
            return {'wav':str(wav),'mp3':str(files['mp3']),'elapsed_seconds':time.monotonic()-started,'runtime':json.loads((self.workspace/'runtime.json').read_text())}
        finally:
            if events:events.close()
            self.stop()
