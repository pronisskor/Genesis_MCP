"""Inspect actual saved media; SDK acceptance alone is insufficient."""
import json
from pathlib import Path
import sys
import av
import numpy as np
import wave

base = Path(sys.argv[1]).resolve()
def latest(mode):
    candidates = sorted(base.glob('actual-'+mode+'-*'), reverse=True)
    for folder in candidates:
        file = folder/'result.json'
        if file.is_file():
            report = json.loads(file.read_text(encoding='utf-8'))
            if report.get('passed'):
                return folder, report
    raise AssertionError('No successful actual test: '+mode)

result = {}
for mode in ('video', 'editing'):
    folder, report = latest(mode)
    project = folder/'data/projects'/report['project_id']
    rows = json.loads((project/('mcp-editing/renders/index.json' if mode == 'editing' else 'project.json')).read_text(encoding='utf-8'))
    row = (rows if mode == 'editing' else rows['results'])[0]
    source = Path(row['path'])
    with av.open(str(source)) as container:
        stream = container.streams.video[0]
        width, height, fps = stream.width, stream.height, float(stream.average_rate)
        audio = bool(container.streams.audio)
        frames = list(container.decode(video=0))
    assert len(frames) > 24 and audio
    if mode == 'editing':
        assert (width, height, len(frames), fps) == (320, 180, 48, 24)
        first = frames[12].to_image().getpixel((160, 30))
        second = frames[36].to_image().getpixel((160, 30))
        assert first[0] > first[2]+150 and second[2] > second[0]+150
    else:
        # Existing 540p preset in genesis.resolution; do not change generation.
        assert (width, height, fps) == (1024, 576, 24)
        assert abs(len(frames)/fps-3) < .25
    result[mode] = {'path':str(source),'width':width,'height':height,'fps':fps,'frames':len(frames),'has_audio':audio,'bytes':source.stat().st_size}

for mode in ('voice', 'music'):
    folder, report = latest(mode)
    job = report['jobs'][0]['state']
    source = (folder/'data/tts/audio'/(job['output_id']+'.wav') if mode == 'voice' else folder/'data/music/results'/report['project_id']/job['output_id']/'song.wav')
    with wave.open(str(source),'rb') as wav:
        rate, count = wav.getframerate(), wav.getnframes()
        assert wav.getsampwidth() == 2
        samples = np.frombuffer(wav.readframes(count),dtype='<i2').astype(np.float64)/32768
    peak, rms = float(np.max(np.abs(samples))), float(np.sqrt(np.mean(samples*samples)))
    duration = count/rate
    assert peak > .001 and rms > .0001 and duration > 1
    if mode == 'music':
        assert abs(duration-10) < 1
        with av.open(str(source.with_name('song.mp3'))) as container:
            assert container.streams.audio
    result[mode] = {'path':str(source),'seconds':duration,'sample_rate':rate,'peak':peak,'rms':rms,'bytes':source.stat().st_size}

(base/'MEDIA_VERIFIED.json').write_text(json.dumps({'passed':True,'actual_media':result},indent=2,ensure_ascii=False),encoding='utf-8')
print(json.dumps({'passed':True,'actual_media':result},ensure_ascii=False))
