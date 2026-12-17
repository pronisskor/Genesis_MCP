"""Generate a short H3 video and VoxCPM speech through the packaged real application."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import time


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding='utf-8')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--distribution', required=True, type=Path)
    parser.add_argument('--photo', required=True, type=Path)
    parser.add_argument('--out', required=True, type=Path)
    args = parser.parse_args()
    distribution = args.distribution.resolve()
    app_root = distribution / 'app'
    resources = app_root / 'resources'
    out = args.out.resolve()
    assert not out.exists(), 'Verification must have fresh data'
    out.mkdir(parents=True)
    runtime_root = resources / 'runtime'
    assert Path(sys.executable).resolve() == runtime_root / 'python.exe'
    assert sys.version_info[:3] == (3, 13, 18)
    sys.path.insert(0, str(resources / 'backend'))
    from genesis.runtime.generation import ProviderContext
    from genesis.api.app import create_app
    from fastapi.testclient import TestClient
    model_root = Path(json.loads((app_root / 'installation.json').read_text(encoding='utf-8'))['model_root'])
    speech_root = Path(json.loads((resources / 'voxcpm2-runtime.json').read_text(encoding='utf-8'))['root'])
    os.environ.update(GENESIS_RELEASE_TRACK='minimax-h3-16gb', GENESIS_TTS_ROOT=str(speech_root),
                      HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', PYTHONDONTWRITEBYTECODE='1')
    context = ProviderContext('common', str(runtime_root / 'python.exe'), str(runtime_root),
        str(runtime_root / 'generation-runtime.json'), hashlib.sha256((runtime_root / 'generation-runtime.json').read_bytes()).hexdigest())
    proof = {'passed': False, 'python': sys.version, 'app_python': str(Path(sys.executable)),
             'distribution_version': json.loads((resources / 'update-release.json').read_text())['version']}
    app = create_app(out / 'data', 'newpy-integrated-generation-check', model_root=model_root, runtime=context)
    try:
        with TestClient(app, headers={'X-Genesis-Token': 'newpy-integrated-generation-check'}) as client:
            project = app.state.projects.create('New Python integrated generation verification')
            references = app.state.projects.import_inputs(project.id, [args.photo.resolve()])
            prompt = ('subject_definitions:\n<Subject 1> is the silver-haired older Korean man in <Picture 1>.\n'
                      'summary:\nHe introduces himself while facing the camera.\n'
                      'reference_retention_analysis:\nPreserve his face, hair, dark suit, tie, seated posture and bookshelf background.\n'
                      'detailed_description:\n[Shot 1] A steady front-facing shot. He looks into the camera and speaks calmly: '
                      '<d>[Korean] 안녕하세요. 윤태준 입니다.</d> Natural synchronized lip movement, a subtle blink and gentle breathing.\n'
                      'overall_soundscape:\nA clear mature Korean male voice and quiet indoor room tone.\n'
                      'non_diegetic_music:\nN/A.')
            response = client.post('/jobs/video', json={'project_id': project.id, 'model_id': 'minimax-h3',
                'prompt': prompt, 'duration_seconds': 3, 'fps': 24, 'seed': 188, 'h3_randomize_seed': False,
                'sampler': 'lcm', 'h3_first_pass_steps': 6, 'h3_refine_steps': 1, 'upscale_factor': 2,
                'reference_image_paths': references, 'resolution': {'preset': '540p', 'ratio': '9:16'}})
            assert response.status_code == 200, response.text
            identity = response.json()['id']
            started = time.monotonic()
            previous = None
            while time.monotonic() - started < 2400:
                job = client.get('/jobs/' + identity).json()
                state = (job['state'], job['phase'], round(job['progress'], 3))
                if state != previous:
                    print('NEWPY_H3', json.dumps(state), flush=True)
                    previous = state
                if job['state'] in {'completed', 'failed', 'cancelled'}:
                    break
                time.sleep(1)
            else:
                client.post('/jobs/' + identity + '/cancel')
                raise TimeoutError('H3 generation did not finish within the verification limit')
            assert job['state'] == 'completed', job.get('error')
            video = next(result for result in app.state.projects.get(project.id).results if result.id in job['output_ids'])
            import av
            with av.open(video.path) as container:
                stream = container.streams.video[0]
                width, height = stream.width, stream.height
                frames = sum(1 for _ in container.decode(stream))
            assert frames > 1 and width > 0 and height > 0
            with av.open(video.path) as container:
                audio_samples = sum(frame.samples for frame in container.decode(audio=0))
            assert audio_samples > 0
            receipts = list((out / 'data/h3-runs').glob('*/server_receipt.json'))
            assert receipts
            receipt = json.loads(receipts[-1].read_text(encoding='utf-8'))
            actual_h3 = receipt['runtime']['python_executable']
            assert Path(actual_h3).resolve() == Path(sys.executable).resolve()
            proof['h3'] = {'completed': True, 'python': actual_h3, 'elapsed_seconds': time.monotonic() - started,
                          'width': width, 'height': height, 'decoded_frames': frames, 'audio_samples': audio_samples,
                          'output': str(video.path)}
            write(out / 'verification.json', proof)
            response = client.post('/tts/generate', json={'project_id': project.id, 'mode': 'speech',
                'text': '안녕하세요. 윤태준 입니다.', 'gender': 'male', 'age': '70s', 'style_preset': 'default'})
            assert response.status_code == 200, response.text
            voice = response.json()
            deadline = time.monotonic() + 300
            actual_speech = None
            while time.monotonic() < deadline:
                process = app.state.tts.tasks[voice['id']].get('process')
                if process is not None:
                    actual_speech = process.args[0]
                voice = client.get('/tts/jobs/' + voice['id']).json()
                if voice['state'] not in {'running', 'cancelling'}:
                    break
                time.sleep(.2)
            assert voice['state'] == 'completed', voice
            assert Path(actual_speech).resolve() == Path(sys.executable).resolve()
            import numpy as np
            wav = app.state.tts.audio(voice['output_id'])
            with av.open(wav) as container:
                rate = container.streams.audio[0].rate
                decoded = list(container.decode(audio=0))
            samples = sum(frame.samples for frame in decoded)
            audio = np.concatenate([frame.to_ndarray().reshape(-1) for frame in decoded])
            assert samples > 0 and np.isfinite(audio).all() and float(np.max(np.abs(audio))) > .001
            proof['speech'] = {'completed': True, 'python': actual_speech, 'rate': rate,
                               'samples': samples, 'duration_seconds': samples / rate, 'output': str(wav)}
            proof['passed'] = True
    finally:
        write(out / 'verification.json', proof)
    print('NEWPY_INTEGRATED_GENERATION_VERIFIED', json.dumps(proof, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
