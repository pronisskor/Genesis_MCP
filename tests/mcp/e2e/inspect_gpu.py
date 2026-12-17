"""Inspect an actually generated output; never generates or modifies video."""
import av,json,sys,math
from pathlib import Path
import numpy as np
file=Path(sys.argv[1]);out=Path(sys.argv[2]);frames=[]
with av.open(str(file)) as container:
    video=container.streams.video[0];width,height=video.width,video.height
    duration=float(video.duration*video.time_base)
    for frame in container.decode(video=0):frames.append(frame.reformat(width=64,height=64,format='rgb24').to_ndarray())
samples=0;squares=0.0;count=0
with av.open(str(file)) as container:
    assert container.streams.audio
    for frame in container.decode(audio=0):
        array=frame.to_ndarray().astype(np.float64);squares+=float(np.sum(array*array));count+=array.size;samples+=frame.samples
motion=float(np.abs(np.diff(np.stack(frames).astype(np.float32),axis=0)).mean())
report=dict(width=width,height=height,duration_seconds=duration,decoded_frames=len(frames),motion_mean_absolute_difference=motion,audio_samples=samples,audio_rms=math.sqrt(squares/count))
assert len(frames)>=72 and motion>.1 and samples>0 and report['audio_rms']>0
out.write_text(json.dumps(report,indent=2),encoding='utf-8');print(json.dumps(report))
