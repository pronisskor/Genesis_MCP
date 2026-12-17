"""Project-owned audio clips for the MiniMax H3 Ref2VA workflow."""
from io import BytesIO
import json
from pathlib import Path
import re
from uuid import uuid4
import wave

from genesis.storage.projects import atomic_json


MAX_FILES = 3
MAX_BYTES = 16 * 1024 * 1024
SAMPLE_RATE = 32000
MIN_FRAMES = 2 * SAMPLE_RATE
MAX_FRAMES = 15 * SAMPLE_RATE
FORMATS = {'.wav': 'wav', '.mp3': 'mp3', '.m4a': 'mov', '.flac': 'flac'}


def audio_directory(projects, project_id):
    project = projects.directory(project_id)
    projects.get(project_id)
    directory = project / 'h3-audio-references'
    if directory.resolve() != directory:
        raise ValueError('프로젝트의 참조 음성 폴더를 확인하세요.')
    return directory


def import_audio(projects, project_id, name, raw):
    import av

    directory = audio_directory(projects, project_id)
    name = Path(name.replace('\\', '/')).name
    format_name = FORMATS.get(Path(name).suffix.lower())
    if not format_name or not raw or len(raw) > MAX_BYTES:
        raise ValueError('16MB 이하의 WAV, MP3, M4A 또는 FLAC 음성을 선택하세요.')

    pcm = bytearray()
    resampler = av.AudioResampler(format='s16', layout='stereo', rate=SAMPLE_RATE)

    def append(frames):
        for frame in frames:
            if len(pcm) // 4 + frame.samples > MAX_FRAMES:
                raise ValueError('참조 음성 파일 한 개는 2~15초여야 합니다.')
            pcm.extend(frame.to_ndarray().tobytes())

    try:
        with av.open(BytesIO(raw), format=format_name) as container:
            if not container.streams.audio or any(
                    not (stream.disposition & av.stream.Disposition.attached_pic) for stream in container.streams.video):
                raise ValueError('음성 파일을 선택하세요.')
            for frame in container.decode(audio=0):
                append(resampler.resample(frame))
            append(resampler.resample(None))
    except av.FFmpegError as error:
        raise ValueError('참조 음성 파일을 읽을 수 없습니다.') from error
    frames = len(pcm) // 4
    if frames < MIN_FRAMES:
        raise ValueError('참조 음성 파일 한 개는 2~15초여야 합니다.')

    identity = uuid4().hex
    directory.mkdir(exist_ok=True)
    audio = directory / f'{identity}.wav'
    details = {'id': identity, 'name': name, 'seconds': frames / SAMPLE_RATE}
    try:
        with wave.open(str(audio), 'wb') as output:
            output.setparams((2, 2, SAMPLE_RATE, 0, 'NONE', 'not compressed'))
            output.writeframes(pcm)
        atomic_json(directory / f'{identity}.json', details)
    except Exception:
        audio.unlink(missing_ok=True)
        raise
    return details


def _owned_file(directory, identity, suffix):
    if not re.fullmatch(r'[a-f0-9]{32}', identity):
        raise ValueError('참조 음성 번호를 확인하세요.')
    path = directory / (identity + suffix)
    if path.resolve() != path or not path.is_file():
        raise ValueError('이 프로젝트에서 참조 음성을 찾을 수 없습니다.')
    return path


def audio_details(projects, project_id, identity):
    directory = audio_directory(projects, project_id)
    _owned_file(directory, identity, '.wav')
    return json.loads(_owned_file(directory, identity, '.json').read_bytes())


def resolve_audio(projects, project_id, identities):
    directory = audio_directory(projects, project_id)
    if len(identities) > MAX_FILES or len(set(identities)) != len(identities):
        raise ValueError('서로 다른 참조 음성을 최대 3개까지 선택하세요.')
    paths = [_owned_file(directory, identity, '.wav') for identity in identities]
    total = 0
    for path in paths:
        try:
            with wave.open(str(path), 'rb') as clip:
                frames = clip.getnframes()
                if (clip.getnchannels(), clip.getsampwidth(), clip.getframerate()) != (2, 2, SAMPLE_RATE):
                    raise ValueError('참조 음성 파일의 형식이 변경됐습니다.')
                if not MIN_FRAMES <= frames <= MAX_FRAMES or len(clip.readframes(frames)) != frames * 4:
                    raise ValueError('참조 음성 파일이 손상됐거나 길이가 2~15초를 벗어났습니다.')
                total += frames
        except (wave.Error, EOFError, OSError) as error:
            raise ValueError('참조 음성 파일을 읽을 수 없습니다.') from error
    if total > MAX_FRAMES:
        raise ValueError('참조 음성의 전체 길이는 15초 이하여야 합니다.')
    return paths
