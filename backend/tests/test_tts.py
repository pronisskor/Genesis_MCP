import json
from pathlib import Path
import sys
import threading
import time

import pytest

from genesis.jobs.manager import BusyError
from genesis.tts.service import SpeechRequest, SpeechService
from genesis.tts.runtime import MODEL_FILES


class Projects:
    def get(self, identity):
        if identity != 'project':
            raise FileNotFoundError(identity)
        return {'id': identity}


class Slot:
    def __init__(self):
        self.lock = threading.RLock()
        self.owner = None

    def reserve_sequence(self, owner):
        if self.owner:
            raise BusyError(self.owner)
        self.owner = owner

    def release_sequence(self, owner):
        if self.owner == owner:
            self.owner = None


@pytest.fixture
def service(tmp_path):
    runtime = tmp_path / 'runtime'
    for name in ('.venv/Scripts/python.exe', *(f'model/{name}' for name in MODEL_FILES)):
        target = runtime / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.touch()
    value = SpeechService(tmp_path, Projects(), Slot(), runtime_root=runtime)
    code = """import json,sys,wave
from pathlib import Path
data=json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
with wave.open(data['output'],'wb') as wav:
 wav.setparams((1,2,24000,24000,'NONE','not compressed'))
 wav.writeframes(b'\\x10\\x00'*24000)
"""
    value._command = lambda path: [sys.executable, '-c', code, str(path)]
    yield value
    value.shutdown()


def complete(service, identity):
    until = time.monotonic() + 10
    while time.monotonic() < until:
        job = service.get(identity)
        if job['state'] not in {'running', 'cancelling'}:
            return job
        time.sleep(.02)
    raise AssertionError('job did not finish')


def test_favorites_survive_restart_removing_favorite_preserves_audio(service):
    job = complete(service, service.submit(SpeechRequest(project_id='project', mode='voice'))['id'])
    assert job['state'] == 'completed'
    assert service.voices()[0]['favorite'] is False
    voice_id = job['voice_id']
    service.favorite(voice_id, True)
    reopened = SpeechService(service.root.parent, Projects(), Slot(), service.runtime_root)
    assert reopened.voice(voice_id)['favorite'] is True
    reopened.favorite(voice_id, False)
    assert reopened.voice(voice_id)['favorite'] is False
    assert reopened.audio(job['output_id']).is_file()
    assert service.clips('project') == []


def test_speech_uses_selected_reference_and_keeps_result(service):
    voice = complete(service, service.submit(SpeechRequest(project_id='project', mode='voice'))['id'])
    requests = []
    command = service._command
    def capture(path):
        requests.append(json.loads(path.read_text(encoding='utf-8')))
        return command(path)
    service._command = capture
    job = complete(service, service.submit(SpeechRequest(project_id='project', text='한국어 대사', voice_id=voice['voice_id']))['id'])
    assert job['state'] == 'completed'
    request = requests[0]
    assert request['reference'] == str(service.audio(voice['output_id']))
    assert service.clips('project')[0]['id'] == job['output_id']
    assert len(service.voices()) == 1
    assert not (service.root / 'work' / job['id']).exists()


def test_project_removal_removes_clips_but_preserves_favorite_reference(service):
    removed = complete(service, service.submit(SpeechRequest(project_id='project', text='지울 대사'))['id'])
    retained = complete(service, service.submit(SpeechRequest(project_id='project', text='즐겨찾을 목소리'))['id'])
    service.favorite(retained['voice_id'], True)
    service.delete_project('project')
    assert service.clips('project') == []
    with pytest.raises(FileNotFoundError):
        service.audio(removed['output_id'])
    assert service.audio(retained['output_id']).is_file()
    assert service.voice(retained['voice_id'])['favorite']


def test_project_removal_preserves_voice_used_by_another_project(service):
    original = complete(service, service.submit(SpeechRequest(project_id='project', text='첫 대사'))['id'])
    library = service._read()
    library['clips'].append({**library['clips'][0], 'id': 'other', 'project_id': 'another'})
    service._write(library)
    service.delete_project('project')
    assert service.voice(original['voice_id']) is not None
    assert service.audio(original['output_id']).is_file()


def test_other_gpu_owner_blocks_tts_and_cancel_releases_slot(service):
    service.jobs.owner = 'image'
    with pytest.raises(BusyError):
        service.submit(SpeechRequest(project_id='project', mode='voice'))
    service.jobs.owner = None
    service._command = lambda path: [sys.executable, '-c', 'import time;time.sleep(30)']
    job = service.submit(SpeechRequest(project_id='project', mode='voice'))
    with pytest.raises(BusyError):
        service.jobs.reserve_sequence('video')
    service.cancel(job['id'])
    assert complete(service, job['id'])['state'] == 'cancelled'
    assert service.jobs.owner is None


def test_failure_releases_gpu_and_does_not_publish_partial_results(service):
    service._command = lambda path: [sys.executable, '-c', 'raise RuntimeError("test failure")']
    job = complete(service, service.submit(SpeechRequest(project_id='project', text='안녕하세요'))['id'])
    assert job['state'] == 'failed'
    assert service.jobs.owner is None
    assert service.voices() == []
    assert service.clips('project') == []


def test_invalid_input_or_audio_identity_is_rejected(service):
    with pytest.raises(ValueError):
        SpeechRequest(project_id='project', text=' ')
    with pytest.raises(ValueError):
        service.audio('../library')
    with pytest.raises(ValueError):
        service.submit(SpeechRequest(project_id='project', text='안녕', voice_id='missing'))


def test_default_controls_are_preserved_in_worker_request_and_result_voice(service):
    requests = []
    command = service._command
    def capture(path):
        requests.append(json.loads(path.read_text(encoding='utf-8')))
        return command(path)
    service._command = capture
    job = complete(service, service.submit(SpeechRequest(project_id='project', text='한국어 대사',
        gender='female', age='70s', voice_type='husky', style_preset='narration'))['id'])
    assert job['state'] == 'completed'
    request = requests[0]
    assert request['reference'] is None
    assert (request['gender'],request['age'],request['voice_type'],request['style_preset']) == ('female','70s','husky','narration')
    voice = service.voice(job['voice_id'])
    assert (voice['age'],voice['voice_type'],voice['style_preset']) == ('70s','husky','narration')


def test_new_random_voice_does_not_clone_a_previously_selected_favorite(service):
    first = complete(service, service.submit(SpeechRequest(project_id='project',mode='voice'))['id'])
    second = complete(service, service.submit(SpeechRequest(project_id='project',mode='voice',
        voice_id=first['voice_id'],gender='male',age='60s'))['id'])
    assert second['voice_id'] != first['voice_id']
    assert service.voice(second['voice_id'])['gender'] == 'male'
