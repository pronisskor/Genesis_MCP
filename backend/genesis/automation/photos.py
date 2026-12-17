"""Resolve only this project's imported photos; provider copies are short lived."""
from contextlib import contextmanager
from contextvars import ContextVar
import hashlib
from io import BytesIO
import json
from pathlib import Path
from uuid import uuid4
from PIL import Image, ImageOps


_MAX_BYTES = 80_000_000
_MAX_PIXELS = 40_000_000
_photo_input_pool = ContextVar('automation_photo_input_pool', default=None)


def resolve_photos(projects, project_id, attachments):
    project = projects.get(project_id)
    root = (projects.directory(project_id) / 'inputs').resolve()
    resolved = []
    total = 0
    for photo in attachments:
        index = int(photo.reference.split(':')[1])
        if index >= len(project.inputs):
            raise ValueError('현재 프로젝트에서 첨부 사진을 찾을 수 없습니다.')
        path = Path(project.inputs[index]).resolve(strict=True)
        if not path.is_relative_to(root) or not path.is_file():
            raise ValueError('현재 프로젝트의 사진만 첨부할 수 있습니다.')
        total += path.stat().st_size
        if total > _MAX_BYTES:
            raise ValueError('첨부 사진 용량이 큽니다. 사진을 나눠 보내세요.')
        try:
            with Image.open(path) as img:
                if img.width * img.height > _MAX_PIXELS:
                    raise ValueError('첨부 사진의 크기가 너무 큽니다.')
                img.verify()
        except (OSError, Image.DecompressionBombError):
            raise ValueError('첨부한 사진 파일을 읽을 수 없습니다.') from None
        resolved.append((photo, path))
    return resolved


def composer_photos(projects, project_id, kind):
    """Snapshot current video selections using only exact registered input paths."""
    # The image/upscale/cut requests have no PhotoReference-compatible input contract.
    if kind != 'video':
        return []
    from genesis.automation.contracts import PhotoReference
    with projects.lock:
        project = projects.get(project_id)
        draft = project.requests.get(kind, {})
        references = draft.get('reference_image_paths') or []
        if not isinstance(references, list):
            raise ValueError('현재 선택한 레퍼런스 사진을 확인하세요.')
        selected = [(path, 'reference') for path in references] if references else [
            (draft.get('start_image_path'), 'start'), (draft.get('end_image_path'), 'end')]
        attachments = []
        for path, role in selected:
            if path is None or path == '':
                continue
            if not isinstance(path, str) or path not in project.inputs:
                raise ValueError('현재 프로젝트에서 선택한 사진만 사용할 수 있습니다.')
            attachments.append(PhotoReference(reference=f'input:{project.inputs.index(path)}', role=role))
        return resolve_photos(projects, project_id, attachments)


def _normalized(image):
    result = ImageOps.exif_transpose(image).convert('RGB')
    result.thumbnail((2048, 2048))
    return result


def stage_photos(resolved, folder):
    images = []
    for n, (photo, original) in enumerate(resolved, 1):
        # Neutral filenames avoid leaking source names or hints to vision tests.
        path = Path(folder) / f'photo_{n:02d}.png'
        with Image.open(original) as img:
            image = _normalized(img)
            image.save(path)
        images.append({'reference': photo.reference, 'role': photo.role,
            'label': f'사진 {n}', 'path': str(path), 'mime_type': 'image/png'})
    return images


def _snapshot(path):
    """Decode one immutable in-memory snapshot, without modifying its source."""
    try:
        with Path(path).open('rb') as handle:
            data = handle.read(_MAX_BYTES + 1)
        if len(data) > _MAX_BYTES:
            raise ValueError('첨부 사진 용량이 큽니다. 사진을 나눠 보내세요.')
        with Image.open(BytesIO(data)) as image:
            if image.width * image.height > _MAX_PIXELS:
                raise ValueError('첨부 사진의 크기가 너무 큽니다.')
            image.verify()
        with Image.open(BytesIO(data)) as image:
            normalized = _normalized(image)
        return data, normalized
    except (OSError, Image.DecompressionBombError):
        raise ValueError('앱에서 반환한 사진 파일을 읽을 수 없습니다.') from None


def _pixel_digest(image):
    return image.size, hashlib.sha256(image.tobytes()).hexdigest()


def _visual_receipt(image):
    return {**{key: image[key] for key in ('reference', 'role', 'label')}, 'pixels_delivered': True}


class PhotoInputPool:
    """Turn-local pixels captured only from the app's trusted file boundary."""
    def __init__(self, folder, initial_images=()):
        self.folder = Path(folder).resolve(strict=True)
        self.images = [dict(image) for image in initial_images]
        self._assets = {}
        self._digests = {}
        self._pixels = {}
        self._total_bytes = 0
        for image in self.images:
            path = Path(image['path']).resolve(strict=True)
            if path.parent != self.folder:
                raise ValueError('사진 전달용 임시 파일 위치를 확인하세요.')
            data, normalized = _snapshot(path)
            self._total_bytes += len(data)
            if self._total_bytes > _MAX_BYTES:
                raise ValueError('첨부 사진 용량이 큽니다. 사진을 나눠 보내세요.')
            self._digests[hashlib.sha256(data).hexdigest()] = image
            self._pixels[_pixel_digest(normalized)] = image

    def capture(self, path, media_type, asset_metadata):
        if not isinstance(media_type, str) or not media_type.startswith('image/'):
            return None
        identity = json.dumps(asset_metadata, ensure_ascii=False, sort_keys=True, allow_nan=False)
        data, normalized = _snapshot(path)
        digest = hashlib.sha256(data).hexdigest()
        if identity in self._assets and self._assets[identity] != digest:
            raise ValueError('같은 앱 사진의 내용이 변경되어 전달하지 않았습니다.')
        pixels = _pixel_digest(normalized)
        existing = self._digests.get(digest) or self._pixels.get(pixels)
        if existing is not None:
            self._assets[identity] = digest
            self._digests[digest] = existing
            return _visual_receipt(existing)
        if self._total_bytes + len(data) > _MAX_BYTES:
            raise ValueError('첨부 사진 용량이 큽니다. 사진을 나눠 보내세요.')
        number = len(self.images) + 1
        destination = self.folder / f'photo_tool_{number:02d}_{uuid4().hex}.png'
        try:
            with destination.open('xb') as handle:
                normalized.save(handle, format='PNG')
        except BaseException:
            destination.unlink(missing_ok=True)
            raise
        image = {'reference': f'operation-image:{number}', 'role': 'reference', 'label': f'사진 {number}',
                 'path': str(destination), 'mime_type': 'image/png'}
        self.images.append(image)
        self._assets[identity] = digest
        self._digests[digest] = image
        self._pixels[pixels] = image
        self._total_bytes += len(data)
        return _visual_receipt(image)


@contextmanager
def capture_photo_inputs(pool):
    token = _photo_input_pool.set(pool)
    try:
        yield pool
    finally:
        _photo_input_pool.reset(token)


def capture_operation_image(path, media_type, asset_metadata):
    """Called with an actual FileResponse path, never a model-provided asset JSON."""
    pool = _photo_input_pool.get()
    return pool.capture(path, media_type, asset_metadata) if pool is not None else None
