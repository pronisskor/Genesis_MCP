import json
import time
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch
import pytest
from test_tts_queue import system, enqueue, wait_queue, queue_path
from genesis.tts.controls import generation_kwargs
from genesis.tts.service import SpeechRequest, SpeechService


def generate(client, project, **kwargs):
    job = client.post('/tts/generate', json={'project_id':project,'text':'한국어 대사입니다.',**kwargs}).json()
    deadline=time.monotonic()+12
    while time.monotonic()<deadline:
        job=client.get('/tts/jobs/'+job['id']).json()
        if job['state'] not in {'running','cancelling'}:
            assert job['state']=='completed',job
            return job
        time.sleep(.02)
    raise AssertionError(job)


def test_results_delete_is_project_scoped_persistent_and_preserves_saved_voice(system):
    app,client,project,_=system
    job=generate(client,project)
    identity=job['output_id']
    client.put('/tts/voices/'+job['voice_id']+'/favorite',json={'favorite':True})
    other=client.post('/projects',json={'name':'다른 프로젝트'}).json()['id']
    assert client.delete(f'/projects/{other}/tts/results/{identity}').status_code==404
    assert len(client.get(f'/projects/{project}/tts').json())==1
    assert client.delete(f'/projects/{project}/tts/results/{identity}').status_code==200
    assert client.get(f'/projects/{project}/tts').json()==[]
    assert client.get('/tts/audio/'+identity).content[:4]==b'RIFF'
    assert app.state.tts.voice(job['voice_id'])['favorite']
    reopened=SpeechService(app.state.tts.root.parent,app.state.projects,app.state.jobs,app.state.tts.runtime_root)
    assert reopened.clips(project)==[]
    assert reopened.voice(job['voice_id'])['favorite']
    reopened.shutdown()


def test_completed_result_delete_removes_queue_row_after_reload(system):
    app,client,project,_=system
    item=enqueue(client,project)
    client.post(queue_path(project)+'/start',json={})
    row=wait_queue(client,project)['items'][0]
    assert client.delete(f'/projects/{project}/tts/results/'+row['output_id']).status_code==200
    assert client.get(queue_path(project)).json()['items']==[]
    app.state.tts.queue.rows.clear()
    assert client.get(queue_path(project)).json()['items']==[]


def test_voice_delete_clears_visible_selection_and_pending_reference_without_deleting_result(system):
    app,client,project,_=system
    voice=generate(client,project,mode='voice')['voice_id']
    enqueue(client,project,voice_id=voice)
    assert client.delete('/tts/voices/'+voice).status_code==200
    assert not client.get('/tts/voices').json()
    assert client.get(queue_path(project)).json()['items'][0]['request']['voice_id'] is None
    app.state.tts.queue.rows.clear()
    assert client.post(queue_path(project)+'/start',json={}).status_code==200
    row=wait_queue(client,project)['items'][0]
    assert row['state']=='completed' and row['voice_id']!=voice
    assert client.delete('/tts/voices/'+row['voice_id']).status_code==200
    assert len(client.get(f'/projects/{project}/tts').json())==1
    assert client.get('/tts/audio/'+row['output_id']).content[:4]==b'RIFF'


def test_clear_filters_and_historic_entries_preserves_results(system):
    app,client,project,_=system
    generate(client,project)
    enqueue(client,project,'완료할 대사')
    client.post(queue_path(project)+'/start',json={});wait_queue(client,project)
    enqueue(client,project,'대기할 대사')
    value=client.delete(queue_path(project)+'?scope=completed').json()
    assert len(value['items'])==1 and value['items'][0]['state']=='pending'
    assert len(value['hidden_output_ids'])==2
    assert len(client.get(f'/projects/{project}/tts').json())==2
    assert client.delete(queue_path(project)+'?scope=pending').json()['items']==[]
    assert client.delete(f'/projects/{project}/tts/results').json()==[]
    assert client.delete(queue_path(project)+'?scope=wrong').status_code==422


def test_busy_delete_rejected_and_failed_write_keeps_library(system):
    app,client,project,_=system
    voice=generate(client,project,mode='voice')['voice_id']
    app.state.tts.active='busy'
    assert client.delete('/tts/voices/'+voice).status_code==409
    assert client.delete(f'/projects/{project}/tts/results').status_code==409
    app.state.tts.active=None
    before=app.state.tts._read()
    with patch.object(app.state.tts,'_write',side_effect=OSError('disk failed')):
        with pytest.raises(OSError):app.state.tts.delete_voice(voice)
    assert app.state.tts._read()==before
    enqueue(client,project)
    app.state.tts.queue.active=True;app.state.tts.queue.project_id=project
    assert client.delete(queue_path(project)).status_code==409
    app.state.tts.queue.active=False


def test_reference_transcript_is_saved_and_sent_to_worker(system):
    app,client,project,_=system
    voice=generate(client,project,mode='voice')['voice_id']
    assert app.state.tts.voice(voice)['transcript']=='안녕하세요, 오늘도 좋은 하루 보내세요.'
    assert client.put('/tts/voices/'+voice+'/transcript',json={'text':'정확한 참고 대사.'}).status_code==200
    seen=[];original=app.state.tts._command
    def command(path):
        seen.append(json.loads(path.read_text(encoding='utf-8')))
        return original(path)
    app.state.tts._command=command
    generate(client,project,voice_id=voice,clone_mode='continuation')
    assert seen[0]['reference_text']=='정확한 참고 대사.'
    assert seen[0]['text']=='한국어 대사입니다.'


def test_korean_text_is_preserved_for_single_upstream_generation():
    text=('한국어 단어를 중간에서 자르지 않도록 확인합니다. ' * 20).strip()
    value=generation_kwargs({'text':text,'reference':'full.wav'})
    assert value['text']==text
    assert generation_kwargs({'text':'  첫 줄\n둘째 줄  ','reference':'full.wav'})['text']=='첫 줄\n둘째 줄'


def test_standalone_worker_does_not_shadow_standard_queue():
    folder=Path(__file__).resolve().parents[1]/'genesis/tts'
    code="import sys,runpy;sys.path.insert(0,sys.argv[1]);runpy.run_path(sys.argv[1]+'/worker.py',run_name='worker_test');import queue;assert callable(queue.Queue)"
    subprocess.run([sys.executable,'-c',code,str(folder)],check=True,capture_output=True,timeout=20)


def test_voice_tab_bulk_delete_and_favorite_clear_have_distinct_effects(system):
    app,client,project,_=system
    first=generate(client,project,mode='voice')['voice_id']
    second=generate(client,project,mode='voice')['voice_id']
    client.put('/tts/voices/'+first+'/favorite',json={'favorite':True})
    value=client.delete('/tts/voices?scope=favorites').json()
    assert len(value)==2 and not any(row['favorite'] for row in value)
    assert client.get('/tts/audio/'+first).status_code==200
    assert client.delete('/tts/voices?scope=reference').json()==value
    assert client.delete('/tts/voices?scope=generated').json()==[]
    assert client.delete('/tts/voices?scope=wrong').status_code==422
