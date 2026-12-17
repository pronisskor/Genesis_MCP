"""Isolated inference worker; PCM is mapped and only small windows reach models."""
import json
import os
from pathlib import Path
import sys
import time


def send(value):
    print(json.dumps(value, ensure_ascii=False), flush=True)


def assign_speaker(embedding, centroids, counts, speech_seconds):
    """Short replies cannot establish or move a persistent speaker identity."""
    import numpy as np
    distances = [1 - float(np.dot(embedding, c)) for c in centroids]
    best = int(np.argmin(distances)) if distances else -1
    if speech_seconds < 1.5:
        # A nearby voice is only a tentative label. Keep the spoken content,
        # including replies from a new person who has not spoken long enough.
        return (best if best >= 0 and distances[best] <= .60 else -1), True
    uncertain = False
    if best < 0 or distances[best] > .60:
        if len(centroids) < 64:
            best = len(centroids); centroids.append(embedding.copy()); counts.append(1)
        else:
            uncertain = True
    else:
        uncertain = distances[best] > .42
        counts[best] += 1
        centroids[best] += (embedding - centroids[best]) / min(counts[best], 20)
        centroids[best] /= max(float(np.linalg.norm(centroids[best])), 1e-8)
    return best, uncertain


def main():
    config = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
    if config.get('extra_site'):
        sys.path.insert(0, config['extra_site'])
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', HF_HUB_DISABLE_IMPLICIT_TOKEN='1',
        HF_HUB_DISABLE_TELEMETRY='1', DO_NOT_TRACK='1', TOKENIZERS_PARALLELISM='false')
    handles = []
    dlls = Path(config['cuda_dlls'])
    if os.name == 'nt' and dlls.is_dir():
        handles.append(os.add_dll_directory(str(dlls)))
        os.environ['PATH'] = str(dlls) + os.pathsep + os.environ.get('PATH', '')
    import numpy as np
    import torch
    torch.set_num_threads(4)
    import torch.distributed.tensor
    from speechbrain.inference.speaker import EncoderClassifier
    from speechbrain.utils.fetching import LocalStrategy
    import stable_whisper
    from genesis.cut_edit.refinement import refine_repetitions
    from genesis.cut_edit.acoustic import RepetitionVerifier
    from faster_whisper.vad import get_speech_timestamps, VadOptions
    folder = Path(config['models'])
    encoder = EncoderClassifier.from_hparams(source=str(folder / 'spkrec-ecapa-voxceleb'),
        savedir=str(Path(config['output']) / 'speaker-runtime'), run_opts={'device': 'cpu'},
        overrides={'pretrained_path': str(folder / 'spkrec-ecapa-voxceleb')}, local_strategy=LocalStrategy.COPY)
    model = stable_whisper.load_faster_whisper(str(folder / 'faster-whisper-large-v3'), device='cuda', compute_type='int8_float16',
                         local_files_only=True, cpu_threads=4, num_workers=1)
    pcm = np.memmap(config['pcm'], dtype='<f4', mode='r')
    repetition_verifier = RepetitionVerifier(folder / 'wav2vec2-base-en/model.pt')
    duration = config['duration']; rate = 16000
    centroids = []; counts = []; languages = set(); word_count = 0
    started = time.monotonic()
    send({'event': 'ready', 'pid': os.getpid()})
    # 30s core + 2s context at either end; assignment by word midpoint avoids duplicates.
    for index, start_sample in enumerate(range(0, round(duration * rate), 30 * rate)):
        end_sample = min(round(duration * rate), start_sample + 30 * rate)
        left = max(0, start_sample - 2 * rate); right = min(round(duration * rate), end_sample + 2 * rate)
        audio = np.zeros(right - left, dtype=np.float32)
        available = min(right, len(pcm)) - left
        if available > 0:
            audio[:available] = pcm[left:left + available]
        regions = get_speech_timestamps(audio, VadOptions(min_silence_duration_ms=200,
            min_speech_duration_ms=100, speech_pad_ms=0, threshold=.5))
        words = []; speech = []; protected = []
        for region in regions:
            a, b = region['start'], region['end']
            global_a, global_b = (left + a) / rate, (left + b) / rate
            if global_b > start_sample / rate and global_a < end_sample / rate:
                speech.append({'start': max(start_sample / rate, global_a), 'end': min(end_sample / rate, global_b)})
            # Short noises are preserved as VAD islands but not assigned a guessed language.
            if b - a < .30 * rate:
                continue
            piece = audio[max(0, a - 1600):min(len(audio), b + 1600)]
            with torch.inference_mode():
                embedding = encoder.encode_batch(torch.from_numpy(piece.copy()).unsqueeze(0)).squeeze().cpu().numpy()
            embedding /= max(float(np.linalg.norm(embedding)), 1e-8)
            best, uncertain_speaker = assign_speaker(embedding, centroids, counts, (b - a) / rate)
            speaker = f'speaker-{best + 1}' if best >= 0 else 'speaker-unknown'
            # Recognize each speech island separately so Whisper cannot silently
            # collapse a failed first take and its repetition into a single sentence.
            for local in range(a, b, 12 * rate):
                stop = min(b, local + 12 * rate)
                lo = max(0, a - 1600, local - 1600); hi = min(len(audio), stop + 1600)
                segments, info = model.transcribe_original(audio[lo:hi], beam_size=5, language=None,
                    word_timestamps=True, condition_on_previous_text=False, vad_filter=False,
                    hallucination_silence_threshold=1.0)
                for segment in segments:
                    for word in segment.words or []:
                        wa = (left + lo) / rate + word.start; wb = (left + lo) / rate + word.end
                        mid = (wa + wb) / 2
                        if not start_sample / rate <= mid < end_sample / rate or not (left + local) / rate <= mid < (left + stop) / rate:
                            continue
                        wa = max(0., min(duration, wa)); wb = max(wa, min(duration, wb))
                        if wb <= wa:
                            continue
                        unreliable = bool(word.probability < .65 or uncertain_speaker or segment.avg_logprob < -1 or config.get('multiple_audio_tracks', False))
                        row = {'start': wa, 'end': wb, 'text': word.word, 'probability': float(word.probability),
                               'language': info.language, 'speaker': speaker, 'uncertain': unreliable,
                               'speaker_uncertain': bool(uncertain_speaker),
                               'overlap': False, 'overlap_status': 'not independently resolved; ambiguous speaker changes protected',
                               'interpolated': False, 'alignment': 'whisper word timestamp',
                               'vad_start': global_a, 'vad_end': global_b}
                        words.append(row); languages.add(info.language)
                        if unreliable:
                            protected.append({'start': wa, 'end': wb})
        words.sort(key=lambda w: (w['start'], w['end']))
        refined_count = refine_repetitions(model, audio, words, left / rate,
                                          boundary_verifier=repetition_verifier)
        protected = [{'start': w['start'], 'end': w['end']} for w in words if w['uncertain']]
        # Contradictory word timing / very fast speaker switches remain intact.
        for previous, current in zip(words, words[1:]):
            if current['start'] < previous['end'] or (previous['speaker'] != current['speaker'] and current['start'] - previous['end'] < .25):
                previous['uncertain'] = current['uncertain'] = True
                protected.append({'start': previous['start'], 'end': current['end']})
        if start_sample:
            protected.append({'start': max(0., start_sample / rate - .35), 'end': min(duration, start_sample / rate + .35)})
        if end_sample / rate < duration:
            protected.append({'start': max(0., end_sample / rate - .35), 'end': min(duration, end_sample / rate + .35)})
        word_count += len(words)
        chunk = {'start': start_sample / rate, 'end': end_sample / rate, 'words': words, 'speech': speech,
                 'protected': protected, 'pcm_samples': len(audio), 'refined_words': refined_count}
        destination = Path(config['output']) / f'chunk-{index:08d}.json'
        destination.write_text(json.dumps(chunk, ensure_ascii=False), encoding='utf-8')
        send({'event': 'chunk', 'index': index, 'file': destination.name, 'progress': end_sample / rate / duration})
    send({'event': 'finished', 'summary': {'languages': sorted(languages), 'speakers': [f'speaker-{i + 1}' for i in range(len(centroids))],
        'word_count': word_count, 'seconds': time.monotonic() - started, 'max_pcm_seconds': 34,
        'overlap_policy': 'uncertain/rapid speaker changes and multiple audio tracks retained; mixed mono overlap detection is conservative',
        'speaker_method': 'online ECAPA cosine centroids; >=1.5s evidence required for new/update identity; short replies uncertain and preserved; count inferred without user input'}})


if __name__ == '__main__':
    main()
