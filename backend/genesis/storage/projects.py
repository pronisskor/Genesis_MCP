from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import shutil
import threading
from uuid import uuid4
from genesis.contracts.projects import ProjectRecord


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def safe_id(value: str) -> str:
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", value):
        raise ValueError("invalid identifier")
    return value


def atomic_json(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}-{uuid4().hex}.tmp")
    try:
        temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


class ProjectStore:
    def __init__(self, root: Path):
        self.root = Path(root).resolve() / "projects"
        self.lock = threading.RLock()
        from genesis.storage.video_sizes import VideoSizeDefaultsStore
        self.video_sizes = VideoSizeDefaultsStore(root)
        self.request_compatible = None

    def directory(self, project_id: str) -> Path:
        path = (self.root / safe_id(project_id)).resolve()
        path.relative_to(self.root)
        return path

    def create(self, name: str) -> ProjectRecord:
        name = name.strip()
        if not name:
            raise ValueError("프로젝트 이름이 필요합니다.")
        stamp = now()
        project = ProjectRecord(id=uuid4().hex, name=name, created_at=stamp, updated_at=stamp,
                                requests={'video': self.video_sizes.for_model()})
        with self.lock:
            atomic_json(self.directory(project.id) / "project.json", project.model_dump(mode="json"))
        return project

    def get(self, project_id: str) -> ProjectRecord:
        with self.lock:
            path = self.directory(project_id) / 'project.json'
            original = path.read_bytes()
            project = ProjectRecord.model_validate_json(original)
            from genesis.storage.image_retirement import project_requests, archive
            migrated = project_requests(project.requests)
            if migrated != project.requests:
                archive(path, original)
                project.requests = migrated
                atomic_json(path, project.model_dump(mode='json'))
            draft = project.requests.get('video', {})
            resolution = draft.get('resolution', {})
            compatible = self.request_compatible is None or self.request_compatible('video', draft)
            if compatible and (not resolution or (resolution.get('source_size_auto') and not resolution.get('source_size_explicit'))):
                project.requests['video'] = {**draft, **self.video_sizes.for_model(draft.get('model_id', 'ltx-2.3'))}
            return project

    def list(self) -> list[ProjectRecord]:
        if not self.root.exists():
            return []
        return sorted([self.get(path.parent.name) for path in self.root.glob("*/project.json")], key=lambda p: p.updated_at, reverse=True)

    def save(self, project: ProjectRecord):
        with self.lock:
            project.updated_at = now()
            atomic_json(self.directory(project.id) / "project.json", project.model_dump(mode="json"))

    def save_request(self, project_id: str, kind: str, request: dict):
        with self.lock:
            project = self.get(project_id)
            previous = project.requests.get(kind, {})
            compatible = self.request_compatible is None or self.request_compatible(kind, previous)
            if kind in {'video', 'image'}:
                slots = project.requests.setdefault('model_drafts', {})
                if not isinstance(slots, dict):
                    raise ValueError('프로젝트의 모델별 입력 기록을 확인하세요.')
                models = slots.setdefault(kind, {})
                if not isinstance(models, dict):
                    raise ValueError('프로젝트의 모델별 입력 기록을 확인하세요.')
                identity = request.get('model_id') or request.get('image_model') or ('ltx-2.3' if kind == 'video' else 'default')
                models[identity] = request
            if not previous or compatible:
                project.requests[kind] = request
            self.save(project)

    def request_view(self, project: ProjectRecord):
        """Only active, compatible drafts enter the agent's working context."""
        values = {kind: raw for kind, raw in project.requests.items() if kind != 'model_drafts'}
        if self.request_compatible is None:
            return values
        slots = project.requests.get('model_drafts', {})
        for kind in ('video', 'image'):
            if kind in values and not self.request_compatible(kind, values[kind]):
                candidates = slots.get(kind, {}) if isinstance(slots, dict) else {}
                values[kind] = next((raw for raw in candidates.values() if self.request_compatible(kind, raw)), {}) if isinstance(candidates, dict) else {}
        return values

    def rename(self, project_id: str, name: str) -> ProjectRecord:
        name=name.strip()
        if not name or len(name)>120:raise ValueError('프로젝트 이름은 1~120자로 입력하세요.')
        with self.lock:
            project=self.get(project_id)
            project.name=name
            self.save(project)
            return project

    def import_input(self, project_id: str, source: Path) -> str:
        return self.import_inputs(project_id, [source])[0]

    def import_inputs(self, project_id: str, sources: list[Path], *,
                      display_name: Callable[[str], str] | None = None) -> list[str]:
        if not sources:
            raise ValueError("추가할 사진을 선택하세요.")
        with self.lock:
            project = self.get(project_id)
            sources = [Path(source).resolve(strict=True) for source in sources]
            if any(not source.is_file() for source in sources):
                raise ValueError("입력 사진 파일을 찾을 수 없습니다.")
            destinations = [self.directory(project_id) / "inputs" / (uuid4().hex + source.suffix.lower())
                            for source in sources]
            destinations[0].parent.mkdir(parents=True, exist_ok=True)
            try:
                for source, destination in zip(sources, destinations):
                    shutil.copyfile(source, destination)
                    project.inputs.append(str(destination))
                    name = display_name(source.name) if display_name else source.name
                    metadata = {'name': name, 'created_at': now()}
                    if name != source.name:
                        metadata['original_name'] = source.name
                    project.input_metadata[str(destination)] = metadata
                self.save(project)
            except BaseException:
                for destination in destinations:
                    destination.unlink(missing_ok=True)
                raise
            return [str(destination) for destination in destinations]

    def delete(self, project_id: str):
        with self.lock:
            candidate=self.root/safe_id(project_id)
            target=candidate.resolve(strict=True)
            if target.parent!=self.root or target!=candidate or not target.is_dir():
                raise ValueError('프로젝트 저장 위치를 확인할 수 없어 삭제하지 않았습니다.')
            self.get(project_id)
            # A failed master copy/index commit keeps the source project intact.
            from genesis.storage.shared_references import SharedReferenceStore
            library = SharedReferenceStore(self)
            with library.lock:
                data, _ = library.sync()
                for key, identifier in data['sources'].items():
                    if key.startswith(project_id + '/') and identifier not in data['deleted_ids']:
                        record = data['items'].get(identifier)
                        if record:
                            library.asset_path(record, verify=True)
            # Remove app-owned copies only; never follow the input/result record's external paths.
            shutil.rmtree(target)
