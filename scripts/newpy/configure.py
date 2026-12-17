"""Write only installation-local model paths; no system Python, registry or PATH edits."""
import argparse
import json
from pathlib import Path


def configure(installation, model_root, h3_model_root=None, speech_root=None, music_root=None):
    installation = installation.resolve(strict=True)
    app = installation / 'app'
    assert (app / 'Genesis.exe').is_file(), 'Select an extracted Genesis_newPY installation'
    models = model_root.resolve(strict=True)
    if not models.is_dir():
        raise ValueError('모델 폴더를 선택하세요.')
    (app / 'installation.json').write_text(json.dumps({'schema_version': 1, 'model_root': str(models)}, indent=2), encoding='utf-8')
    h3 = h3_model_root.resolve(strict=True) if h3_model_root else models
    (app / 'h3-models.json').write_text(json.dumps({'model_root': str(h3)}, indent=2), encoding='utf-8')
    if speech_root is not None:
        speech = speech_root.resolve(strict=True)
        (app / 'resources/voxcpm2-runtime.json').write_text(json.dumps({'root': str(speech)}, indent=2), encoding='utf-8')
    music = music_root.resolve(strict=True) if music_root else installation / 'models/ace-step-1.5'
    (app / 'resources/music-runtime.json').write_text(json.dumps({'root': str(music)}, indent=2), encoding='utf-8')
    return {'configured': True, 'shared_python': 'app/resources/runtime/python.exe', 'python_version': '3.13.18'}


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--installation', type=Path, required=True)
    parser.add_argument('--model-root', type=Path, required=True)
    parser.add_argument('--h3-model-root', type=Path)
    parser.add_argument('--speech-root', type=Path)
    parser.add_argument('--music-root', type=Path)
    args = parser.parse_args()
    print(json.dumps(configure(args.installation, args.model_root, args.h3_model_root, args.speech_root, args.music_root)))
