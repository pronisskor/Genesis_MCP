"""Generation contract aligned with OpenBMB/VoxCPM tag 2.0.3 app.py."""
import json
from pathlib import Path
import runpy
import sys
import types
import numpy as np
import pytest
from genesis.tts import controls
from test_tts_queue import system, enqueue, wait_queue, queue_path
from test_tts_management import generate


def test_default_reference_has_no_extra_instruction_or_transcript():
    result=controls.generation_kwargs(dict(text='  한국어 대사입니다.  ',reference='full.wav',reference_text='참고 대사',clone_mode='reference'))
    assert result==dict(text='한국어 대사입니다.',reference_wav_path='full.wav',cfg_value=2.0,inference_timesteps=10,normalize=False,denoise=False)


def test_continuation_matches_original_mode_and_ignores_style():
    result=controls.generation_kwargs(dict(text='새 대사입니다.',reference='full.wav',reference_text='참고 대사입니다.',clone_mode='continuation',style_preset='whisper',style='다른 말투'))
    assert result['text']=='새 대사입니다.'
    assert result['prompt_text']=='참고 대사입니다.'
    assert result['prompt_wav_path']==result['reference_wav_path']=='full.wav'


def test_control_parentheses_are_removed_like_original():
    result=controls.generation_kwargs(dict(text='대사',reference='full.wav',style='차분하게 (천천히)（또렷하게）'))
    assert result['text']=='(차분하게 천천히또렷하게)대사'


def test_invalid_continuation_is_rejected():
    with pytest.raises(ValueError):controls.generation_kwargs(dict(text='대사',clone_mode='continuation'))
    with pytest.raises(ValueError):controls.generation_kwargs(dict(text='대사',reference='x.wav',clone_mode='continuation'))
    with pytest.raises(ValueError):controls.generation_kwargs(dict(text=' '))


def exercise_worker(tmp_path,monkeypatch,request):
    writes=[];calls=[];reads=[]
    class SoundFile:
        @staticmethod
        def info(path):return types.SimpleNamespace(duration=40,samplerate=10000,channels=1)
        @staticmethod
        def read(path,**kwargs):
            reads.append(kwargs)
            count=min(400000,kwargs.get('frames',400000))
            return np.ones((count,1),dtype=np.float32)*.02,10000
        @staticmethod
        def write(path,audio,rate,**kwargs):writes.append((path,audio,rate,kwargs))
    class Model:
        tts_model=types.SimpleNamespace(sample_rate=48000)
        @staticmethod
        def generate(**kwargs):calls.append(kwargs);return np.ones(4800,dtype=np.float32)*.02
    monkeypatch.setitem(sys.modules,'soundfile',SoundFile)
    monkeypatch.setitem(sys.modules,'torch',types.SimpleNamespace(cuda=types.SimpleNamespace(is_available=lambda:False)))
    monkeypatch.setitem(sys.modules,'voxcpm',types.SimpleNamespace(VoxCPM=types.SimpleNamespace(from_pretrained=lambda *a,**k:Model())))
    monkeypatch.setitem(sys.modules,'controls',controls)
    path=tmp_path/'request.json';path.write_text(json.dumps({'model':'model','output':str(tmp_path/'out.wav'),**request}),encoding='utf-8')
    monkeypatch.setattr(sys,'argv',['worker',str(path)])
    module=runpy.run_path(str(Path(controls.__file__).with_name('worker.py')),run_name='worker_test')
    module['main']()
    return calls,writes,reads


def test_long_script_is_one_model_call_without_inserted_silence(tmp_path,monkeypatch):
    text=('긴 한국어 문장을 그대로 전달합니다. '*30).strip()
    calls,writes,_=exercise_worker(tmp_path,monkeypatch,dict(text=text,reference='full.wav'))
    assert len(calls)==1
    assert calls[0]['text']==text and calls[0]['reference_wav_path']=='full.wav'
    assert len(writes)==1 and len(writes[0][1])==4800 and writes[0][2]==48000


def test_import_preserves_full_reference_and_precision(tmp_path,monkeypatch):
    _,writes,reads=exercise_worker(tmp_path,monkeypatch,dict(prepare=True,source='full.wav'))
    assert 'frames' not in reads[0]
    assert len(writes)==1 and len(writes[0][1])==400000
    assert writes[0][3]['subtype']=='FLOAT'


def test_api_modes_are_explicit_and_saved_in_queue(system):
    app,client,project,_=system
    voice=generate(client,project,mode='voice')['voice_id']
    seen=[];original=app.state.tts._command
    def command(path):
        seen.append(json.loads(path.read_text(encoding='utf-8')))
        return original(path)
    app.state.tts._command=command
    generate(client,project,voice_id=voice)
    assert seen[-1]['clone_mode']=='reference' and seen[-1]['reference_text']==''
    row=enqueue(client,project,voice_id=voice,clone_mode='continuation',style_preset='whisper')
    assert client.post(queue_path(project)+'/start',json={}).status_code==200
    assert wait_queue(client,project)['items'][0]['state']=='completed'
    assert seen[-1]['clone_mode']=='continuation' and seen[-1]['reference_text']==app.state.tts.voice(voice)['transcript']
    app.state.tts.queue.rows.clear()
    assert client.get(queue_path(project)).json()['items'][0]['request']['clone_mode']=='continuation'


def test_api_continuation_requires_a_voice_with_transcript(system):
    app,client,project,_=system
    voice=generate(client,project)['voice_id']
    assert client.post('/tts/generate',json={'project_id':project,'text':'대사','clone_mode':'continuation','voice_id':voice}).status_code==422
    assert client.post('/tts/generate',json={'project_id':project,'text':'대사','clone_mode':'continuation'}).status_code==422
    assert app.state.jobs.sequence_id is None


def test_deleted_continuation_voice_falls_back_to_captured_default(system):
    app,client,project,_=system
    voice=generate(client,project,mode='voice')['voice_id']
    enqueue(client,project,voice_id=voice,clone_mode='continuation')
    assert client.delete('/tts/voices/'+voice).status_code==200
    snapshot=client.get(queue_path(project)).json()['items'][0]['request']
    assert snapshot['voice_id'] is None and snapshot['clone_mode']=='reference'
    assert client.post(queue_path(project)+'/start',json={}).status_code==200
    assert wait_queue(client,project)['items'][0]['state']=='completed'
