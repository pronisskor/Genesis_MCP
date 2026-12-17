"""Runs in the VoxCPM environment, never in the image/video Python runtime."""
import argparse
import json
from pathlib import Path
import sys
from controls import generation_kwargs

# Standalone worker must not shadow Python's standard queue module with tts/queue.py.
sys.path[:] = [entry for entry in sys.path if Path(entry).resolve() != Path(__file__).resolve().parent]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('request')
    args = parser.parse_args()
    request = json.loads(Path(args.request).read_text(encoding='utf-8'))
    import numpy as np
    import soundfile as sf
    output = Path(request['output'])
    if request.get('prepare'):
        info = sf.info(request['source'])
        if not 1 <= info.duration <= 60 or not 8000 <= info.samplerate <= 192000 or not 1 <= info.channels <= 8:
            raise ValueError('1~60초의 음성 파일을 선택하세요.')
        audio, rate = sf.read(request['source'], dtype='float32', always_2d=True)
        if not np.isfinite(audio).all():
            raise ValueError('음성 파일을 확인하세요.')
        audio = audio.mean(axis=1)
        if np.max(np.abs(audio)) < 0.001:
            raise ValueError('소리가 있는 음성 파일을 선택하세요.')
        sf.write(output, audio, rate, subtype='FLOAT')
        return
    kwargs = generation_kwargs(request)
    import torch
    from voxcpm import VoxCPM
    model = VoxCPM.from_pretrained(request['model'], load_denoiser=False,
                                  optimize=False, device='cuda' if torch.cuda.is_available() else 'cpu')
    rate = model.tts_model.sample_rate
    audio = np.asarray(model.generate(**kwargs), dtype=np.float32)
    if not len(audio) or not np.isfinite(audio).all() or np.max(np.abs(audio)) < 0.001:
        raise ValueError('음성을 만들지 못했습니다. 다시 생성해 주세요.')
    sf.write(output, audio, rate)
    print(json.dumps({'stage': 'generating', 'part': 1, 'total': 1}), flush=True)


if __name__ == '__main__':
    main()
