import json
from pathlib import Path
import sys
import threading
import time

import pytest
from fastapi.testclient import TestClient
from genesis.api.app import create_app
from genesis.jobs.manager import BusyError
from genesis.tts.runtime import MODEL_FILES


WAV_WORKER = """import json,sys,time,wave
from pathlib import Path
data=json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
time.sleep(float(data.get('test_delay',.08)))
with wave.open(data['output'],'wb') as wav:
 wav.setparams((1,2,24000,24000,'NONE','not compressed'));wav.writeframes(b'\\x00\\x00'*24000)
"""


@pytest.fixture
def system(tmp_path,monkeypatch):
    runtime=tmp_path/'runtime'
    for name in ('.venv/Scripts/python.exe',*(f'model/{name}' for name in MODEL_FILES)):
        path=runtime/name;path.parent.mkdir(parents=True,exist_ok=True);path.touch()
    monkeypatch.setenv('GENESIS_TTS_ROOT',str(runtime))
    monkeypatch.setenv('GENESIS_RELEASE_TRACK','base')
    app=create_app(tmp_path/'data','tts-queue-token')
    with TestClient(app) as client:
        client.headers['X-Genesis-Token']='tts-queue-token'
        project=client.post('/projects',json={'name':'음성 목록'}).json()['id']
        app.state.tts._command=lambda path:[sys.executable,'-c',WAV_WORKER,str(path)]
        yield app,client,project,tmp_path/'data'


def queue_path(project):return f'/projects/{project}/tts/queue'


def enqueue(client,project,text='대사입니다.',**settings):
    response=client.post(queue_path(project),json={'project_id':project,'text':text,**settings})
    assert response.status_code==200,response.text
    return response.json()


def wait_queue(client,project,predicate=None):
    deadline=time.monotonic()+12
    while time.monotonic()<deadline:
        response=client.get(queue_path(project));assert response.status_code==200,response.text
        value=response.json()
        if (predicate(value) if predicate else value['state']=='idle'):return value
        time.sleep(.02)
    raise AssertionError(value)


def test_enqueued_settings_and_favorite_reference_run_in_order_and_persist(system):
    app,client,project,root=system
    voice_job=client.post('/tts/generate',json={'project_id':project,'mode':'voice'}).json()
    deadline=time.monotonic()+6
    while time.monotonic()<deadline:
        voice_job=client.get('/tts/jobs/'+voice_job['id']).json()
        if voice_job['state']=='completed':break
        time.sleep(.02)
    assert voice_job['state']=='completed',voice_job
    voice=voice_job['voice_id']
    client.put('/tts/voices/'+voice+'/favorite',json={'favorite':True})
    seen=[]
    def command(path):
        seen.append(json.loads(path.read_text(encoding='utf-8')))
        return [sys.executable,'-c',WAV_WORKER,str(path)]
    app.state.tts._command=command
    first=enqueue(client,project,'첫 번째 대사',voice_id=voice,gender='female',age='70s',voice_type='husky',style_preset='whisper')
    second=enqueue(client,project,'두 번째 대사',voice_id=voice,style_preset='narration')
    assert first['request']['age']=='70s' and first['request']['voice_id']==voice
    started=client.post(queue_path(project)+'/start',json={});assert started.status_code==200,started.text
    snapshot=wait_queue(client,project)
    assert [row['state'] for row in snapshot['items']]==['completed','completed']
    assert [row['text'] for row in seen]==['첫 번째 대사','두 번째 대사']
    assert all(row['reference']==str(app.state.tts.audio(voice_job['output_id'])) for row in seen)
    assert seen[0]['age']=='70s' and seen[0]['style_preset']=='whisper'
    assert all(client.get('/tts/audio/'+row['output_id']).content[:4]==b'RIFF' for row in snapshot['items'])
    assert app.state.jobs.sequence_id is None
    assert client.delete(queue_path(project)+'/'+first['id']).status_code==200
    after_remove=client.get(queue_path(project)).json()
    assert snapshot['items'][0]['output_id'] in after_remove['hidden_output_ids']
    assert len(client.get(f'/projects/{project}/tts').json())==2,'Removing a queue entry must preserve WAV results'


def test_removed_completed_item_stays_hidden_after_restart_without_deleting_wave(system):
    app,client,project,root=system
    item=enqueue(client,project)
    assert client.post(queue_path(project)+'/start',json={}).status_code==200
    done=wait_queue(client,project)['items'][0]
    assert client.delete(queue_path(project)+'/'+item['id']).status_code==200
    app.state.tts.shutdown()
    restarted=create_app(root,'tts-queue-token')
    with TestClient(restarted) as reopened:
        reopened.headers['X-Genesis-Token']='tts-queue-token'
        queue=reopened.get(queue_path(project)).json()
        assert queue['items']==[] and done['output_id'] in queue['hidden_output_ids']
        assert reopened.get('/tts/audio/'+done['output_id']).content[:4]==b'RIFF'
        assert len(reopened.get(f'/projects/{project}/tts').json())==1


def test_batch_holds_actual_cacheaware_reservation_and_stop_keeps_pending(system):
    app,client,project,_=system
    assert type(app.state.jobs).__name__=='CacheAwareJobs'
    def slow(path):return [sys.executable,'-c',WAV_WORKER.replace('.08','2'),str(path)]
    app.state.tts._command=slow
    first=enqueue(client,project,'중지할 대사');second=enqueue(client,project,'대기할 대사')
    assert client.post(queue_path(project)+'/start',json={}).status_code==200
    active=wait_queue(client,project,lambda q:any(i['job_id'] for i in q['items']))
    owner=app.state.jobs.sequence_id;assert owner
    with pytest.raises(BusyError):app.state.jobs.reserve_sequence('video-or-image')
    assert client.post(queue_path(project)+'/start',json={}).status_code==200
    assert app.state.jobs.sequence_id==owner
    assert client.delete(queue_path(project)+'/'+first['id']).status_code==409
    assert client.post(queue_path(project)+'/stop',json={}).status_code==200
    stopped=wait_queue(client,project)
    assert [i['state'] for i in stopped['items']]==['cancelled','pending']
    assert app.state.jobs.sequence_id is None
    app.state.tts._command=lambda path:[sys.executable,'-c',WAV_WORKER,str(path)]
    assert client.post(queue_path(project)+'/start',json={'item_ids':[second['id']]}).status_code==200
    assert wait_queue(client,project)['items'][1]['state']=='completed'


def test_stop_between_items_does_not_submit_the_next_pending_item(system,monkeypatch):
    app,client,project,_=system
    assert type(app.state.jobs).__name__=='CacheAwareJobs'
    first=enqueue(client,project,'완료할 대사');second=enqueue(client,project,'대기로 남길 대사')
    queue=app.state.tts.queue
    original_lock=queue.lock
    boundary=threading.Event();resume=threading.Event()

    class BoundaryLock:
        def __enter__(self):
            if (threading.current_thread() is queue.thread and not boundary.is_set()
                    and queue.rows[project][0]['state']=='completed' and queue.current_id is None):
                # Pause before taking the next-item lock, so stop can finish first.
                boundary.set()
                assert resume.wait(5),'The next-item boundary was not released'
            return original_lock.__enter__()

        def __exit__(self,*args):
            return original_lock.__exit__(*args)

    monkeypatch.setattr(queue,'lock',BoundaryLock())
    try:
        assert client.post(queue_path(project)+'/start',json={}).status_code==200
        assert boundary.wait(5),'The first item did not reach the next-item boundary'
        before=client.get(queue_path(project)).json()
        assert [row['state'] for row in before['items']]==['completed','pending']
        assert before['current_id'] is None
        assert client.post(queue_path(project)+'/stop',json={}).status_code==200
    finally:
        resume.set()
    stopped=wait_queue(client,project)
    assert [row['state'] for row in stopped['items']]==['completed','pending']
    assert stopped['items'][1]['job_id'] is None,'Stop must not submit the next pending item'
    assert len(client.get(f'/projects/{project}/tts').json())==1
    assert app.state.jobs.sequence_id is None


def test_busy_other_job_does_not_consume_list_or_slot(system):
    app,client,project,_=system
    row=enqueue(client,project)
    app.state.jobs.reserve_sequence('another-job')
    response=client.post(queue_path(project)+'/start',json={})
    assert response.status_code==409,response.text
    assert client.get(queue_path(project)).json()['items'][0]['state']=='pending'
    assert app.state.jobs.sequence_id=='another-job'
    app.state.jobs.release_sequence('another-job')


def test_failed_item_continues_then_retries_original_settings(system):
    app,client,project,_=system
    bad=enqueue(client,project,'실패 대사',age='60s',style_preset='bright')
    good=enqueue(client,project,'성공 대사')
    def command(path):
        data=json.loads(path.read_text(encoding='utf-8'))
        return [sys.executable,'-c','raise SystemExit(2)'] if data['text']=='실패 대사' else [sys.executable,'-c',WAV_WORKER,str(path)]
    app.state.tts._command=command
    assert client.post(queue_path(project)+'/start',json={}).status_code==200
    snapshot=wait_queue(client,project)
    assert [i['state'] for i in snapshot['items']]==['failed','completed']
    assert snapshot['items'][0]['error']
    app.state.tts._command=lambda path:[sys.executable,'-c',WAV_WORKER,str(path)]
    assert client.post(queue_path(project)+'/start',json={'item_ids':[bad['id']]}).status_code==200
    retry=wait_queue(client,project)['items'][0]
    assert retry['state']=='completed' and retry['request']['age']=='60s' and retry['request']['style_preset']=='bright'


def test_queue_input_is_project_scoped_and_speech_only(system):
    _,client,project,_=system
    path=queue_path(project)
    assert client.post(path,json={'project_id':'another','text':'대사'}).status_code==422
    assert client.post(path,json={'project_id':project,'mode':'voice'}).status_code==422
    assert client.post(path,json={'project_id':project,'text':' '}).status_code==422
    assert client.post(path,json={'project_id':project,'text':'대사','voice_id':'f'*32}).status_code==422


def test_restart_keeps_pending_settings_and_recovers_published_running_item(system):
    app,client,project,root=system
    done=enqueue(client,project,'이미 생성한 대사',age='50s',style_preset='narration')
    assert client.post(queue_path(project)+'/start',json={}).status_code==200
    snapshot=wait_queue(client,project)
    pending=enqueue(client,project,'재시작 후 남길 대사',gender='male',age='60s',voice_type='clear')
    app.state.tts.shutdown()
    path=root/'tts/queue'/f'{project}.json'
    saved=json.loads(path.read_text(encoding='utf-8'))
    saved['items'][0]['state']='running'  # Simulate a crash after WAV publication, before the queue commit.
    saved['items'][1]['state']='running';saved['items'][1]['job_id']='e'*32
    path.write_text(json.dumps(saved),encoding='utf-8')
    restarted=create_app(root,'tts-queue-token')
    with TestClient(restarted) as reopened:
        reopened.headers['X-Genesis-Token']='tts-queue-token'
        recovered=reopened.get(queue_path(project)).json()
        assert recovered['state']=='idle'
        assert [i['state'] for i in recovered['items']]==['completed','pending']
        assert recovered['items'][0]['output_id']==snapshot['items'][0]['output_id']
        assert recovered['items'][1]['request']['age']=='60s'
        assert recovered['items'][1]['request']['voice_type']=='clear'
        assert recovered['items'][1]['job_id'] is None


def test_project_removal_clears_only_its_speech_list(system):
    app,client,project,root=system
    enqueue(client,project)
    second=client.post('/projects',json={'name':'다른 프로젝트'}).json()['id']
    enqueue(client,second,'다른 목록')
    assert client.delete('/projects/'+project).status_code==200
    assert not (root/'tts/queue'/f'{project}.json').exists()
    assert len(client.get(queue_path(second)).json()['items'])==1
