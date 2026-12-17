import sys,time
from fastapi.testclient import TestClient
from genesis.api.app import create_app
from genesis.tts.runtime import MODEL_FILES


def test_real_app_uses_tts_routes_and_actual_job_manager(tmp_path,monkeypatch):
    runtime=tmp_path/'speech'
    for name in ('.venv/Scripts/python.exe',*(f'model/{name}' for name in MODEL_FILES)):
        path=runtime/name;path.parent.mkdir(parents=True,exist_ok=True);path.touch()
    monkeypatch.setenv('GENESIS_TTS_ROOT',str(runtime))
    monkeypatch.setenv('GENESIS_RELEASE_TRACK','base')
    app=create_app(tmp_path/'data','test-token')
    assert type(app.state.jobs).__name__=='CacheAwareJobs'
    with TestClient(app) as client:
        assert client.get('/tts/health').status_code==401
        client.headers['X-Genesis-Token']='test-token'
        assert client.get('/tts/health').json()['ready']
        project=client.post('/projects',json={'name':'음성 API'}).json()['id']
        app.state.jobs.reserve_sequence('another-generation')
        assert client.post('/tts/generate',json={'project_id':project,'mode':'voice'}).status_code==409
        app.state.jobs.release_sequence('another-generation')
        code="import sys,json,wave; from pathlib import Path; d=json.loads(Path(sys.argv[1]).read_text(encoding='utf-8')); w=wave.open(d['output'],'wb'); w.setparams((1,2,24000,24000,'NONE','not compressed')); w.writeframes(b'\\x00\\x00'*24000); w.close()"
        app.state.tts._command=lambda path:[sys.executable,'-c',code,str(path)]
        task=client.post('/tts/generate',json={'project_id':project,'mode':'voice'}).json()
        for _ in range(100):
            task=client.get('/tts/jobs/'+task['id']).json()
            if task['state']!='running':break
            time.sleep(.02)
        assert task['state']=='completed',task
        voice=task['voice_id']
        assert client.put('/tts/voices/'+voice+'/favorite',json={'favorite':True}).json()['favorite']
        wav=client.get('/tts/audio/'+task['output_id']).content
        assert wav[:4]==b'RIFF'
        assert client.delete('/projects/'+project).status_code==200
        assert client.get('/tts/voices').json()[0]['id']==voice
