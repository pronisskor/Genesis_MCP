"""Shared library facade; legacy input indices retain project-local ownership."""
import hashlib
import re
import shutil
from uuid import uuid4
from pathlib import Path
from PIL import Image, ImageOps
from fastapi import HTTPException

from genesis.contracts.projects import ReferenceFolder
from genesis.storage.shared_references import SharedReferenceStore
from genesis.storage.projects import now


def items(store, project_id, q='', offset=0, limit=24, folder_id=None):
    store.get(project_id)
    library = SharedReferenceStore(store)
    with store.lock, library.lock:
        data, warnings = library.sync()
        resolved_folder = library.folder_id(data, project_id, folder_id) if folder_id else None
        sort = data['folders'][resolved_folder]['sort'] if resolved_folder else 'recent'
        rows = []
        for identifier, record in data['items'].items():
            if identifier in data['deleted_ids'] or q.casefold() not in record['name'].casefold():
                continue
            try:
                library.asset_path(record)
            except HTTPException:
                warnings.append({'reference_id': identifier, 'reason': 'master_missing_or_invalid'})
                continue
            if folder_id is not None and (record.get('folder_id') or '') != (resolved_folder or ''):
                continue
            rows.append(record)
        if sort == 'name_numeric':
            rows.sort(key=numeric_name_key)
        else:
            rows.sort(key=lambda row: (row['created_at'], row['order']), reverse=True)
        public = [{k: v for k, v in row.items() if k not in {'order', 'file', 'sha256', 'size_bytes'}} for row in rows]
        return {'items': public[offset:None if limit is None else offset + limit], 'total': len(public), 'offset': offset, 'limit': limit,
                'folders': [folder.model_dump() for folder in library.folders(data)], 'sort': sort,
                'scope': 'shared', 'migration_warnings': warnings}


def numeric_name_key(row):
    parts = tuple((1, int(part)) if part.isascii() and part.isdigit() else (0, part.casefold())
                  for part in re.split(r'([0-9]+)', row['name']))
    return parts, row['name'].casefold(), row['id']


def require_folder(project, folder_id):
    folder = next((folder for folder in project.reference_folders if folder.id == folder_id), None)
    if not folder:
        raise HTTPException(404, '레퍼런스 폴더를 선택하세요.')
    return folder


def save_folder(store, project_id, name, folder_id=None):
    name = name.strip()
    if not name or len(name) > 80:
        raise HTTPException(422, '폴더 이름을 1~80자로 입력하세요.')
    library = SharedReferenceStore(store)
    with store.lock, library.lock:
        store.get(project_id)
        data, _ = library.sync()
        identifier = library.folder_id(data, project_id, folder_id) if folder_id else None
        if any(folder['name'].casefold() == name.casefold() and folder['id'] != identifier for folder in data['folders'].values()):
            raise HTTPException(409, '같은 이름의 폴더가 있습니다.')
        folder = ReferenceFolder.model_validate(data['folders'][identifier]) if identifier else ReferenceFolder(id='folder-' + uuid4().hex, name=name)
        folder.name = name
        data['folders'][folder.id] = folder.model_dump()
        library.save(data)
        return folder


def move(store, project_id, ids, folder_id):
    return organize(store, project_id, {'reference_ids': ids, 'folder_id': folder_id}, max_items=None)['project']


def set_sort(store, project_id, folder_id, sort):
    if sort not in {'recent', 'name_numeric'}:
        raise HTTPException(422, '최신순 또는 파일 이름 번호순을 선택하세요.')
    library = SharedReferenceStore(store)
    with store.lock, library.lock:
        store.get(project_id)
        data, _ = library.sync()
        identifier = library.folder_id(data, project_id, folder_id)
        folder = ReferenceFolder.model_validate(data['folders'][identifier])
        if folder.sort != sort:
            folder.sort = sort
            data['folders'][identifier] = folder.model_dump()
            library.save(data)
        return folder


def material_reference_ids(store, project_id, material_id):
    from genesis.materials.store import MaterialStore
    if not isinstance(material_id, str):
        raise HTTPException(422, '제작 자료 ID를 선택하세요.')
    try:
        pack = MaterialStore(store).load(project_id, material_id)
    except (ValueError, OSError, KeyError, TypeError):
        raise HTTPException(404, '이 프로젝트에서 제작 자료를 찾을 수 없습니다.') from None
    ids = []
    for item in pack.get('files', []):
        if not isinstance(item, dict) or item.get('kind') != 'image':
            continue
        reference = item.get('reference')
        if not isinstance(reference, str) or not re.fullmatch(r'input:[0-9]+', reference):
            raise HTTPException(422, '자료 사진의 기존 레퍼런스 연결을 확인하세요.')
        ids.append(canonical_id(reference))
    return ids


def organize(store, project_id, payload, *, max_items=500):
    if not isinstance(payload, dict) or set(payload) - {'folder_name', 'folder_id', 'reference_ids', 'material_id', 'sort'}:
        raise HTTPException(422, '레퍼런스 폴더와 기존 사진 ID만 지정하세요.')
    if ('folder_name' in payload) == ('folder_id' in payload) or ('reference_ids' in payload) == ('material_id' in payload):
        raise HTTPException(422, '대상 폴더와 사진 출처를 각각 하나씩 지정하세요.')
    sort = payload.get('sort')
    if 'sort' in payload and (not isinstance(sort, str) or sort not in {'recent', 'name_numeric'}):
        raise HTTPException(422, '최신순 또는 파일 이름 번호순을 선택하세요.')
    name = payload.get('folder_name')
    if 'folder_name' in payload:
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 80:
            raise HTTPException(422, '폴더 이름을 1~80자로 입력하세요.')
        name = name.strip()
    elif payload['folder_id'] is not None and (not isinstance(payload['folder_id'], str) or not payload['folder_id']):
        raise HTTPException(422, '공용 레퍼런스 폴더를 선택하세요.')
    elif payload['folder_id'] is None and 'sort' in payload:
        raise HTTPException(422, '정렬을 저장할 폴더를 선택하세요.')
    library = SharedReferenceStore(store)
    with store.lock, library.lock:
        project = store.get(project_id)
        data, _ = library.sync()
        folder = next((folder for folder in data['folders'].values() if name is not None and folder['name'].casefold() == name.casefold()), None)
        if name is None and payload['folder_id'] is not None:
            folder = data['folders'][library.folder_id(data, project_id, payload['folder_id'])]
        ids = material_reference_ids(store, project_id, payload['material_id']) if 'material_id' in payload else payload['reference_ids']
        if not isinstance(ids, list) or not ids or (max_items is not None and len(ids) > max_items) or any(not isinstance(identifier, str) or not identifier for identifier in ids):
            raise HTTPException(422, '정리할 기존 사진을 선택하세요.')
        ids = list(dict.fromkeys(library.reference_id(data, project_id, identifier) for identifier in ids))
        for identifier in ids:
            library.asset_path(data['items'][identifier])
        created = name is not None and folder is None
        if created:
            folder = ReferenceFolder(id='folder-' + uuid4().hex, name=name).model_dump()
        if folder and sort is not None:
            folder['sort'] = sort
        if folder:
            data['folders'][folder['id']] = folder
        folder_id = folder['id'] if folder else None
        for identifier in ids:
            data['items'][identifier]['folder_id'] = folder_id
        library.save(data)
        return {'folder': folder, 'created': created, 'moved_count': len(ids), 'reference_ids': ids,
                'project': project, 'generation_started': False}


def canonical_id(reference_id):
    if reference_id.startswith('input:'):
        reference_id = 'input-' + reference_id[6:]
    suffix = reference_id[6:]
    if reference_id.startswith('input-') and suffix.isascii() and suffix.isdigit():
        return f'input-{int(suffix)}'
    return reference_id


def remove(store, project_id, reference_id):
    answer = remove_many(store, project_id, [reference_id])
    return {'deleted': True, 'reference_id': answer['reference_ids'][0], 'project': answer['project']}


def remove_many(store, project_id, ids):
    if not isinstance(ids, list) or not ids or any(not isinstance(identifier, str) or not identifier for identifier in ids):
        raise HTTPException(422, '삭제할 레퍼런스 사진을 선택하세요.')
    library = SharedReferenceStore(store)
    with store.lock, library.lock:
        project = store.get(project_id)
        data, _ = library.sync()
        identifiers = list(dict.fromkeys(library.reference_id(data, project_id, identifier, allow_deleted=True) for identifier in ids))
        deleted = set(data['deleted_ids'])
        added = [identifier for identifier in identifiers if identifier not in deleted]
        if added:
            data['deleted_ids'].extend(added)
            library.save(data)
        return {'deleted': True, 'deleted_count': len(added), 'reference_ids': identifiers, 'project': project}


def selectable_path(store, project_id, reference_id):
    library = SharedReferenceStore(store)
    with store.lock, library.lock:
        store.get(project_id)
        data, _ = library.sync()
        identifier = library.reference_id(data, project_id, reference_id)
        return library.asset_path(data['items'][identifier], verify=True)


def select(store, project_id, reference_id):
    """Reuse an owned input or copy a shared master into this project's inputs once."""
    library = SharedReferenceStore(store)
    with store.lock, library.lock:
        project = store.get(project_id)
        data, _ = library.sync()
        identifier = library.reference_id(data, project_id, reference_id)
        record = data['items'][identifier]
        source = library.asset_path(record, verify=True)
        for index, path in enumerate(project.inputs):
            if data['sources'].get(library.source_key(project_id, f'input-{index}')) == identifier:
                try:
                    return owned_path(store, project_id, f'input-{index}')
                except HTTPException:
                    continue
        directory = store.directory(project_id)
        container = (directory / 'inputs').resolve()
        try:
            container.relative_to(directory)
        except ValueError:
            raise HTTPException(422, '프로젝트 입력 사진 보관 위치를 확인하세요.') from None
        container.mkdir(parents=True, exist_ok=True)
        destination = container / (uuid4().hex + source.suffix.lower())
        written = False
        try:
            with destination.open('xb') as output:
                written = True
                with source.open('rb') as handle:
                    shutil.copyfileobj(handle, output)
            project.inputs.append(str(destination))
            project.input_metadata[str(destination)] = {'name': record['name'], 'created_at': now(), 'shared_reference_id': identifier}
            store.save(project)
        except BaseException:
            if written:
                destination.unlink(missing_ok=True)
            raise
        return destination


def owned_path(store, project_id, reference_id):
    reference_id = canonical_id(reference_id)
    project = store.get(project_id)
    directory = store.directory(project_id)
    if reference_id.startswith('ref-'):
        library = SharedReferenceStore(store)
        with store.lock, library.lock:
            data, _ = library.sync()
            identifier = library.reference_id(data, project_id, reference_id, allow_deleted=True)
            record = data['items'].get(identifier)
            if not record:
                raise HTTPException(404, '사진을 찾을 수 없습니다.')
            return library.asset_path(record)
    if reference_id.startswith('input-') and reference_id[6:].isascii() and reference_id[6:].isdigit():
        index = int(reference_id[6:])
        if index >= len(project.inputs):
            raise HTTPException(404, '사진을 찾을 수 없습니다.')
        raw = project.inputs[index]
        container = directory / 'inputs'
    elif reference_id.startswith('result-'):
        result = next((result for result in project.results if result.id == reference_id[7:] and result.media_type.startswith('image/')), None)
        if not result:
            raise HTTPException(404, '사진을 찾을 수 없습니다.')
        raw = result.path
        container = directory / 'results'
    elif reference_id.startswith('media-'):
        from genesis.upscale.media import MediaStore
        try:
            path, info = MediaStore(store).resolve(project_id, 'media:' + reference_id[6:])
        except (ValueError, OSError):
            raise HTTPException(404, '사진을 찾을 수 없습니다.') from None
        if info.media_type != 'image':
            raise HTTPException(404, '사진을 선택하세요.')
        raw = str(path)
        container = directory / 'upscale-inputs'
    else:
        raise HTTPException(404, '사진을 찾을 수 없습니다.')
    try:
        path = Path(raw).resolve(strict=True)
        path.relative_to(container)
        if not path.is_file():
            raise ValueError()
    except FileNotFoundError:
        raise HTTPException(404, '사진을 찾을 수 없습니다.') from None
    except (ValueError, OSError):
        raise HTTPException(422, '프로젝트에 보관된 사진만 사용할 수 있습니다.') from None
    return path


def thumbnail(store, project_id, reference_id):
    path = owned_path(store, project_id, reference_id)
    stamp = path.stat()
    key = hashlib.sha256(f'{path}:{stamp.st_size}:{stamp.st_mtime_ns}'.encode()).hexdigest()
    library = SharedReferenceStore(store)
    cache = library.safe_path('thumbnails')
    cache.mkdir(parents=True, exist_ok=True)
    target = library.safe_path('thumbnails', key + '.jpg')
    if not target.exists():
        try:
            with Image.open(path) as original:
                image = ImageOps.exif_transpose(original)
                image.thumbnail((256, 256), Image.Resampling.LANCZOS)
                image.convert('RGB').save(target, format='JPEG', quality=82)
        except (OSError, ValueError):
            raise HTTPException(422, '사진 미리보기를 만들 수 없습니다.') from None
    return target
