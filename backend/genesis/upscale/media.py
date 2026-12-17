from pathlib import Path
import json
import shutil
from uuid import uuid4
from genesis.contracts.upscale import MediaInfo, UpscaleRequest, target_size
from genesis.storage.projects import safe_id
from genesis.storage.result_naming import result_basename

IMAGE_EXTENSIONS = {'.png', '.jpg', '.jpeg', '.webp', '.bmp', '.tif', '.tiff'}
VIDEO_EXTENSIONS = {'.mp4', '.mov', '.mkv', '.webm', '.avi', '.m4v'}


def inspect_media(path: Path, source_id: str = '', name: str | None = None) -> MediaInfo:
    if path.suffix.lower() in IMAGE_EXTENSIONS:
        from PIL import Image, ImageOps
        with Image.open(path) as image:
            if getattr(image, 'is_animated', False):
                raise ValueError('움직이는 이미지는 영상 파일로 가져오세요.')
            image = ImageOps.exif_transpose(image)
            image.load()
            width, height = image.size
        return MediaInfo(id=source_id, name=name or path.name, media_type='image', width=width, height=height)
    if path.suffix.lower() not in VIDEO_EXTENSIONS:
        raise ValueError('지원하는 이미지 또는 영상 파일을 선택하세요.')
    import av
    with av.open(str(path)) as container:
        if not container.streams.video:
            raise ValueError('영상 프레임이 없는 파일입니다.')
        stream = container.streams.video[0]
        frame = next(container.decode(stream), None)
        if frame is None:
            raise ValueError('영상 프레임을 읽을 수 없습니다.')
        fps = stream.average_rate or stream.guessed_rate
        duration = (float(stream.duration * stream.time_base) if stream.duration is not None else
                    float(container.duration / av.time_base) if container.duration is not None else None)
        if not fps or fps <= 0 or not duration or duration <= 0:
            raise ValueError('영상의 FPS와 재생 길이를 읽을 수 없습니다.')
        # Normalize display orientation in worker instead of inheriting rotation tags.
        rotation = int(getattr(frame, 'rotation', 0)) % 360
        width, height = frame.width, frame.height
        if rotation in {90, 270}:
            width, height = height, width
        return MediaInfo(id=source_id, name=name or path.name, media_type='video', width=width, height=height,
                         fps=float(fps), duration=duration, has_audio=bool(container.streams.audio),
                         frame_count=stream.frames or None)


class MediaStore:
    def __init__(self, projects):
        self.projects = projects

    def folder(self, project_id):
        self.projects.get(project_id)
        return self.projects.directory(project_id) / 'upscale-inputs'

    def records(self, project_id):
        manifest = self.folder(project_id) / 'media.json'
        return json.loads(manifest.read_text(encoding='utf-8')) if manifest.is_file() else {}

    def import_file(self, project_id, source):
        source = Path(source).resolve(strict=True)
        if not source.is_file():
            raise ValueError('파일을 선택하세요.')
        info = inspect_media(source)
        with self.projects.lock:
            if info.media_type == 'image':
                path = self.projects.import_input(project_id,source)
                index = self.projects.get(project_id).inputs.index(path)
                return inspect_media(Path(path),'input:'+str(index),source.name)
            folder = self.folder(project_id)
            folder.mkdir(parents=True, exist_ok=True)
            identifier = uuid4().hex
            destination = folder / (identifier + source.suffix.lower())
            try:
                shutil.copyfile(source, destination)
                info = inspect_media(destination, 'media:' + identifier, source.name)
                records = self.records(project_id)
                records[identifier] = {'file': destination.name, 'info': info.model_dump()}
                temporary = folder / '.media.tmp'
                temporary.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding='utf-8')
                temporary.replace(folder / 'media.json')
            except BaseException:
                destination.unlink(missing_ok=True)
                raise
        return info

    def resolve(self, project_id, source_id):
        category, _, identifier = source_id.partition(':')
        if category == 'input':
            from genesis.storage.references import owned_path
            from fastapi import HTTPException
            if not identifier.isascii() or not identifier.isdigit():raise ValueError('원본 사진을 선택하세요.')
            try:path=owned_path(self.projects,project_id,'input-'+identifier)
            except (HTTPException,FileNotFoundError):raise ValueError('이 프로젝트에 보관된 사진을 선택하세요.') from None
            project=self.projects.get(project_id)
            name=project.input_metadata.get(str(path),{}).get('name',path.name)
            return path,inspect_media(path,'input:'+str(int(identifier)),name)
        safe_id(identifier)
        if category == 'media':
            record = self.records(project_id).get(identifier)
            if not record:
                raise ValueError('프로젝트에 가져온 원본 파일을 선택하세요.')
            folder = self.folder(project_id).resolve()
            path = (folder / record['file']).resolve()
            if not path.is_relative_to(folder):
                raise ValueError('원본 파일 경로가 올바르지 않습니다.')
            name = record['info']['name']
        elif category == 'result':
            project = self.projects.get(project_id)
            result = next((item for item in project.results if item.id == identifier), None)
            if result is None:
                raise ValueError('이 프로젝트의 결과를 선택하세요.')
            path = Path(result.path).resolve()
            if not path.is_relative_to((self.projects.directory(project_id) / 'results').resolve()):
                raise ValueError('결과 파일 경로가 올바르지 않습니다.')
            name = (result_basename(result) if result.metadata.get('result_name_version') == 1 else
                    ('생성 이미지' if result.media_type.startswith('image/') else '생성 영상') + ' ' + identifier[:8])
        else:
            raise ValueError('원본 파일을 선택하세요.')
        if not path.is_file():
            raise ValueError('원본 파일이 없습니다. 다시 가져오세요.')
        return path, inspect_media(path, source_id, name)

    def list(self, project_id):
        with self.projects.lock:
            values = [MediaInfo.model_validate(r['info']) for r in self.records(project_id).values()]
            project = self.projects.get(project_id)
            for n in range(len(project.inputs)):
                try:values.append(self.resolve(project_id,'input:'+str(n))[1])
                except (ValueError,OSError):continue
            for result in project.results:
                try:
                    values.append(self.resolve(project_id, 'result:' + result.id)[1])
                except (ValueError, FileNotFoundError):
                    continue
            return values

    def validate(self, request: UpscaleRequest):
        path, info = self.resolve(request.project_id, request.source_id)
        expected = 'image' if request.operation == 'image' else 'video'
        if info.media_type != expected:
            raise ValueError('이미지 작업에는 이미지, 영상 작업에는 영상을 선택하세요.')
        if request.operation == 'interpolate' and request.target_fps <= info.fps:
            raise ValueError('목표 FPS는 원본 FPS보다 높게 설정하세요.')
        width, height = target_size(request, info.width, info.height)
        if expected == 'video' and (width % 2 or height % 2):
            raise ValueError('이 영상의 가로·세로 크기는 짝수여야 합니다.')
        return path, info, (width, height)
