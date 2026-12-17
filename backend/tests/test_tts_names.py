from urllib.parse import unquote
import pytest
from test_tts_queue import system
from test_tts_management import generate
from genesis.tts.service import SpeechService


def test_voice_names_persist_without_changing_reference_classification_or_wave(system):
    app,client,project,_=system
    generated=generate(client,project,mode='voice')['voice_id']
    with app.state.tts.lock:
        library=app.state.tts._read()
        original=dict(library['voices'][0],id='a'*32,label='참고 목소리',favorite=True)
        library['voices'].append(original)
        app.state.tts._write(library)
    audio=app.state.tts.audio(original['audio_id']).read_bytes()
    for identity,name in [(generated,'엄마 목소리'),(original['id'],'아빠 참고 음성')]:
        row=client.put(f'/tts/voices/{identity}/name',json={'name':'  '+name+'  '})
        assert row.status_code==200,row.text
        assert row.json()['custom_name']==name
        client.put(f'/tts/voices/{identity}/favorite',json={'favorite':True})
    assert app.state.tts.voice(original['id'])['label']=='참고 목소리'
    reopened=SpeechService(app.state.tts.root.parent,app.state.projects,app.state.jobs,app.state.tts.runtime_root)
    assert reopened.voice(generated)['custom_name']=='엄마 목소리'
    assert reopened.voice(original['id'])['favorite']
    reopened.shutdown()
    assert app.state.tts.audio(original['audio_id']).read_bytes()==audio
    assert client.delete('/tts/voices?scope=reference').status_code==200
    assert [v['id'] for v in app.state.tts.voices()]==[generated]
    assert client.put(f'/tts/voices/{original["id"]}/name',json={'name':'삭제됨'}).status_code==404


def test_result_name_is_project_scoped_persistent_and_used_for_safe_wave_download(system):
    app,client,project,_=system
    job=generate(client,project)
    identity=job['output_id']
    before=app.state.tts.audio(identity).read_bytes()
    other=client.post('/projects',json={'name':'다른 프로젝트'}).json()['id']
    route=f'/projects/{project}/tts/results/{identity}/name'
    assert client.put(f'/projects/{other}/tts/results/{identity}/name',json={'name':'접근 실패'}).status_code==404
    renamed=client.put(route,json={'name':'장면 1: 아침/인사'})
    assert renamed.status_code==200,renamed.text
    row=renamed.json()
    assert row['name']=='장면 1: 아침/인사' and row['text']=='한국어 대사입니다.'
    assert client.get(f'/projects/{project}/tts').json()[0]['name']==row['name']
    location=client.get(f'/tts/audio/{identity}/location').json()
    assert location['filename']=='장면 1_ 아침_인사.wav'
    assert unquote(client.get(f'/tts/audio/{identity}/download').headers['content-disposition']).endswith('장면 1_ 아침_인사.wav')
    assert app.state.tts.audio(identity).read_bytes()==before
    assert app.state.tts.audio(identity).name==identity+'.wav'
    reopened=SpeechService(app.state.tts.root.parent,app.state.projects,app.state.jobs,app.state.tts.runtime_root)
    assert reopened.clips(project)[0]['name']==row['name']
    reopened.shutdown()
    for name in ['CON','AUX.wav','...','<>', '공백.wav']:
        assert client.put(route,json={'name':name}).status_code==200
        filename=client.get(f'/tts/audio/{identity}/location').json()['filename']
        assert filename and not any(c in filename for c in '<>:"/\\|?*')
        assert not filename.upper().startswith(('CON.','AUX.'))


@pytest.mark.parametrize('name',['','   ','x'*81,'줄\n바꿈','탭\t이름','제어\x7f문자'])
def test_invalid_name_does_not_overwrite_existing_name(system,name):
    app,client,project,_=system
    job=generate(client,project)
    for route in [f'/tts/voices/{job["voice_id"]}/name',f'/projects/{project}/tts/results/{job["output_id"]}/name']:
        assert client.put(route,json={'name':'보존 이름'}).status_code==200
        before=app.state.tts._read()
        assert client.put(route,json={'name':name}).status_code==422
        assert app.state.tts._read()==before


def test_legacy_and_missing_name_routes(system):
    _,client,project,_=system
    job=generate(client,project)
    assert client.get(f'/tts/audio/{job["output_id"]}/location').json()['filename']==f'MiniGene-voice-{job["output_id"][:8]}.wav'
    assert client.put('/tts/voices/'+'f'*32+'/name',json={'name':'없는 음성'}).status_code==404
    assert client.put(f'/projects/{project}/tts/results/'+ 'f'*32+'/name',json={'name':'없는 결과'}).status_code==404
