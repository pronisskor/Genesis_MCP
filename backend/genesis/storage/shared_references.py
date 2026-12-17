"""Independent reference masters and virtual organization shared by all projects."""
import hashlib
import json
from pathlib import Path
import shutil
import threading
from uuid import uuid4

from fastapi import HTTPException
from PIL import Image

from genesis.contracts.projects import ReferenceFolder
from genesis.storage.projects import atomic_json

IMAGE_SUFFIXES = {'.png', '.jpg', '.jpeg', '.webp', '.bmp', '.tif', '.tiff'}
_locks = {}
_locks_guard = threading.Lock()


class SharedReferenceStore:
    def __init__(self, projects):
        self.projects = projects
        self.root = projects.root.parent / 'references'
        with _locks_guard:
            self.lock = _locks.setdefault(str(self.root), threading.RLock())

    def safe_path(self, *parts):
        try:
            if self.root.resolve() != self.root:
                raise ValueError()
            candidate = self.root.joinpath(*parts)
            resolved = candidate.resolve()
            resolved.relative_to(self.root)
            if resolved != candidate:
                raise ValueError()
            return resolved
        except (OSError, ValueError):
            raise HTTPException(422, '공용 레퍼런스 보관 위치를 확인하세요.') from None

    def load(self):
        path = self.safe_path('index.json')
        if not path.exists():
            return {'version': 1, 'items': {}, 'folders': {}, 'sources': {},
                    'folder_sources': {}, 'deleted_ids': [], 'migration_warnings': []}
        value = json.loads(path.read_text(encoding='utf8'))
        if (not isinstance(value, dict) or value.get('version') != 1
                or any(not isinstance(value.get(key), dict) for key in ('items', 'folders', 'sources', 'folder_sources'))
                or not isinstance(value.get('deleted_ids'), list)):
            raise ValueError('공용 레퍼런스 목록 형식을 확인하세요. 기존 목록은 보존했습니다.')
        if not isinstance(value.setdefault('migration_warnings', []), list):
            raise ValueError('공용 레퍼런스 이전 기록 형식을 확인하세요.')
        return value

    def save(self, value):
        atomic_json(self.safe_path('index.json'), value)

    @staticmethod
    def source_key(project_id, identifier):
        return project_id + '/' + identifier

    def asset_path(self, record, *, verify=False):
        filename = record.get('file')
        if not isinstance(filename, str) or Path(filename).name != filename or '/' in filename or '\\' in filename:
            raise HTTPException(422, '공용 레퍼런스 파일 위치를 확인하세요.')
        path = self.safe_path('assets', filename)
        if not path.is_file():
            raise HTTPException(404, '공용 레퍼런스 사진을 찾을 수 없습니다.')
        if verify:
            with path.open('rb') as handle:
                digest = hashlib.file_digest(handle, 'sha256').hexdigest()
            if path.stat().st_size != record.get('size_bytes') or digest != record.get('sha256'):
                raise HTTPException(409, '보관된 레퍼런스 사진이 변경되어 선택하지 않았습니다.')
        return path

    def folder_id(self, data, project_id, identifier):
        if identifier in data['folders']:
            return identifier
        alias = data['folder_sources'].get(self.source_key(project_id, identifier))
        if alias not in data['folders']:
            raise HTTPException(404, '공용 레퍼런스 폴더를 선택하세요.')
        return alias

    def reference_id(self, data, project_id, identifier, *, allow_deleted=False):
        from genesis.storage.references import canonical_id, owned_path
        identifier = canonical_id(identifier)
        resolved = identifier if identifier in data['items'] or identifier in data['deleted_ids'] else data['sources'].get(self.source_key(project_id, identifier))
        if not resolved:
            # Keep the original ownership error for invalid legacy input paths.
            if not identifier.startswith('ref-'):
                owned_path(self.projects, project_id, identifier)
            raise HTTPException(404, '공용 레퍼런스 사진을 찾을 수 없습니다.')
        if resolved in data['deleted_ids'] and not allow_deleted:
            raise HTTPException(409, '레퍼런스 목록에서 삭제한 사진입니다. 다른 사진을 선택하세요.')
        if resolved not in data['items'] and resolved not in data['deleted_ids']:
            raise HTTPException(404, '공용 레퍼런스 사진을 찾을 수 없습니다.')
        return resolved

    def _copy_master(self, source, identifier, created):
        suffix = source.suffix.lower()
        with source.open('rb') as handle:
            digest = hashlib.file_digest(handle, 'sha256').hexdigest()
        size = source.stat().st_size
        assets = self.safe_path('assets')
        assets.mkdir(parents=True, exist_ok=True)
        target = self.safe_path('assets', identifier + suffix)
        if target.exists():
            with target.open('rb') as handle:
                matches = hashlib.file_digest(handle, 'sha256').hexdigest() == digest
            if not matches or target.stat().st_size != size:
                raise OSError('공용 레퍼런스 보관 파일과 원본이 달라 덮어쓰지 않았습니다.')
        else:
            temporary = self.safe_path('assets', '.' + uuid4().hex + '.tmp')
            try:
                with temporary.open('xb') as output, source.open('rb') as input_file:
                    shutil.copyfileobj(input_file, output)
                with temporary.open('rb') as handle:
                    if hashlib.file_digest(handle, 'sha256').hexdigest() != digest:
                        raise OSError('레퍼런스를 복사하는 동안 원본이 변경됐습니다.')
                temporary.replace(target)
                created.append(target)
            finally:
                temporary.unlink(missing_ok=True)
        return {'file': target.name, 'sha256': digest, 'size_bytes': size}

    def _rows(self, project, warnings):
        rows = [{'id': f'input-{n}', 'source': 'input',
                 'name': project.input_metadata.get(path, {}).get('name', f'사진 {n + 1}'),
                 'created_at': project.input_metadata.get(path, {}).get('created_at', project.created_at),
                 'shared_reference_id': project.input_metadata.get(path, {}).get('shared_reference_id')}
                for n, path in enumerate(project.inputs)]
        rows += [{'id': 'result-' + result.id, 'source': 'result', 'name': Path(result.path).name,
                  'created_at': result.created_at} for result in project.results if result.media_type.startswith('image/')]
        from genesis.upscale.media import MediaStore
        try:
            records = MediaStore(self.projects).records(project.id)
            for identifier, record in records.items():
                if record['info']['media_type'] == 'image':
                    rows.append({'id': 'media-' + identifier, 'source': 'media',
                                 'name': record['info']['name'], 'created_at': project.created_at})
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            warnings.append({'project_id': project.id, 'reason': 'legacy_media_unreadable'})
        return rows

    def sync(self):
        """Copy newly visible legacy images before committing their independent index."""
        from genesis.storage.references import canonical_id, owned_path
        with self.projects.lock, self.lock:
            data = self.load()
            before = json.dumps(data, ensure_ascii=False, sort_keys=True)
            warnings = []
            created = []
            visited = set()
            try:
                for manifest in sorted(self.projects.root.glob('*/project.json')):
                    project_id = manifest.parent.name
                    visited.add(project_id)
                    try:
                        project = self.projects.get(project_id)
                        if project.id != project_id:
                            raise ValueError()
                    except (OSError, ValueError):
                        warnings.append({'project_id': project_id, 'reason': 'project_unreadable'})
                        continue
                    for folder in project.reference_folders:
                        key = self.source_key(project_id, folder.id)
                        if key in data['folder_sources']:
                            continue
                        matches = [f for f in data['folders'].values() if f['name'].casefold() == folder.name.casefold()]
                        if matches:
                            identifier = sorted(matches, key=lambda f: f['id'])[0]['id']
                        else:
                            identifier = 'folder-' + hashlib.sha256(key.encode()).hexdigest()[:32]
                            data['folders'][identifier] = {**folder.model_dump(), 'id': identifier}
                        data['folder_sources'][key] = identifier
                    hidden = {canonical_id(identifier) for identifier in project.hidden_reference_ids}
                    for row in self._rows(project, warnings):
                        key = self.source_key(project_id, row['id'])
                        identifier = data['sources'].get(key) or 'ref-' + hashlib.sha256(key.encode()).hexdigest()
                        if row['id'] in hidden:
                            data['sources'][key] = identifier
                            if identifier not in data['deleted_ids']:
                                data['deleted_ids'].append(identifier)
                            continue
                        if key in data['sources']:
                            continue
                        shared = row.get('shared_reference_id')
                        if shared:
                            if shared in data['items'] or shared in data['deleted_ids']:
                                data['sources'][key] = shared
                            else:
                                warnings.append({'project_id': project_id, 'reference_id': row['id'], 'reason': 'shared_origin_missing'})
                            continue
                        try:
                            source = owned_path(self.projects, project_id, row['id'])
                            if source.suffix.lower() not in IMAGE_SUFFIXES:
                                raise ValueError()
                            with Image.open(source) as image:
                                image.verify()
                        except (HTTPException, OSError, ValueError, Image.DecompressionBombError):
                            warnings.append({'project_id': project_id, 'reference_id': row['id'], 'reason': 'source_missing_or_invalid'})
                            continue
                        copied = self._copy_master(source, identifier, created)
                        original_folder = project.reference_folder_assignments.get(row['id'])
                        folder_id = data['folder_sources'].get(self.source_key(project_id, original_folder)) if original_folder else None
                        data['items'][identifier] = {k: v for k, v in row.items() if k != 'shared_reference_id'} | {
                            'id': identifier, 'source_project_id': project_id, 'source_reference_id': row['id'],
                            'folder_id': folder_id, 'order': len(data['items']), **copied}
                        data['sources'][key] = identifier
                # Keep unresolved source warnings after a source project is gone;
                # while it exists, a successful retry replaces its old warnings.
                warnings = [warning for warning in data['migration_warnings']
                            if warning.get('project_id') not in visited] + warnings
                data['migration_warnings'] = warnings
                if json.dumps(data, ensure_ascii=False, sort_keys=True) != before:
                    self.save(data)
            except BaseException:
                for path in created:
                    path.unlink(missing_ok=True)
                raise
            return data, warnings

    def folders(self, data):
        return [ReferenceFolder.model_validate(folder) for folder in data['folders'].values()]
