"""Migrate stored image inputs only; public requests stay strict."""
import hashlib


def draft(value):
    if not isinstance(value, dict):
        return value
    if value.get('model_id') == 'qwen-image-2.1':
        return {'model_id': 'z-image-turbo', 'prompt': value.get('prompt', '')}
    if value.get('model_id', 'z-image-turbo') == 'z-image-turbo' and value.get('qwen', ...) is None:
        return {key: item for key, item in value.items() if key != 'qwen'}
    return value


def archive(path, original):
    """Keep exact original bytes before changing a persisted project or queue."""
    target = path.with_name(path.stem + '-retired-image-' + hashlib.sha256(original).hexdigest() + '.json')
    if target.exists():
        if target.is_symlink() or target.read_bytes() != original:
            raise ValueError('이전 이미지 입력 보관 파일을 확인하세요.')
    else:
        with target.open('xb') as stream:
            stream.write(original)
            stream.flush()
            import os
            os.fsync(stream.fileno())


def project_requests(requests):
    values = dict(requests)
    if 'image' in values:
        values['image'] = draft(values['image'])
    slots = values.get('model_drafts')
    if isinstance(slots, dict) and isinstance(slots.get('image'), dict):
        values['model_drafts'] = {**slots, 'image': {
            key: draft(value) for key, value in slots['image'].items() if key != 'qwen-image-2.1'}}
    return values
