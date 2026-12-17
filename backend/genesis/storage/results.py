import hashlib
from pathlib import Path
import shutil
from uuid import uuid4
from genesis.contracts.projects import ResultRecord
from genesis.storage.projects import ProjectStore, now, safe_id
from genesis.storage.preferences import output_directory as validate_output_directory
from genesis.storage.registered_result_naming import supports_registered_name,registered_basename
from genesis.storage.result_naming import (MEDIA_EXTENSIONS, build_result_basename, local_now,
    reserve_sequence, result_basename, result_task_kind, validate_result_path)


class ResultStore:
    def __init__(self, projects: ProjectStore):
        self.projects = projects
        self._job_exports = {}

    def external_folder(self, value):
        value=validate_output_directory(value)
        if value is None:return None
        folder=Path(value)
        if folder.is_relative_to(self.projects.root):
            raise ValueError('프로젝트 보관 위치 밖의 저장 폴더를 선택하세요.')
        return folder

    @staticmethod
    def copy_exclusive(source, destination, written):
        # Track only files this operation opened exclusively. An existing file
        # must never become a cleanup candidate, including filename collisions.
        with destination.open('xb') as target:
            written.append(destination)
            with source.open('rb') as handle:shutil.copyfileobj(handle,target)

    @staticmethod
    def matches_file(path, digest, size):
        if not path.is_file() or path.stat().st_size != size:
            return False
        with path.open('rb') as handle:
            return hashlib.file_digest(handle, 'sha256').hexdigest() == digest

    def publish(self, project_id: str, job_id: str, artifacts, *, output_directory=None) -> list[ResultRecord]:
        safe_id(job_id)
        if not artifacts:
            raise ValueError("생성 결과가 없습니다.")
        with self.projects.lock:
            project = self.projects.get(project_id)
            folder = self.projects.directory(project_id) / "results"
            folder.mkdir(parents=True, exist_ok=True)
            external=self.external_folder(output_directory)
            if external:external.mkdir(parents=True,exist_ok=True)
            written, records = [], []
            exports=[]
            try:
                for artifact in artifacts:
                    if artifact.media_type not in MEDIA_EXTENSIONS:
                        raise ValueError("unsupported result format")
                    source = Path(artifact.path)
                    extension = MEDIA_EXTENSIONS[artifact.media_type]
                    if source.suffix.lower() != extension:
                        raise ValueError('결과 파일의 확장자와 실제 형식이 일치하지 않습니다.')
                    if source.stat().st_size == 0:
                        raise ValueError("생성 결과 파일이 비어 있습니다.")
                    result_id = uuid4().hex
                    temporary = folder / ("." + result_id + ".tmp")
                    self.copy_exclusive(source, temporary, written)
                    with temporary.open("rb") as handle:
                        digest = hashlib.file_digest(handle, "sha256").hexdigest()
                    size = temporary.stat().st_size
                    metadata=dict(artifact.metadata)
                    task_kind = result_task_kind(artifact)
                    stamp = local_now()
                    registered=supports_registered_name(metadata)
                    title=metadata.get('registered_result_title')
                    title=title.strip() if isinstance(title,str) else ''
                    if registered and not title:title=project.name
                    number=0
                    while True:
                        if registered:
                            sequence=number
                            name=registered_basename(title,extension,number,[folder,external] if external else [folder])
                        else:
                            sequence = reserve_sequence(self.projects.directory(project_id)) if task_kind else None
                            name = (build_result_basename(project.name, task_kind, sequence, stamp, extension,
                                [folder, external] if external else [folder]) if task_kind else 'Genesis_' + result_id + extension)
                        destination = folder / name
                        validate_result_path(destination)
                        attempt_written = []
                        try:
                            self.copy_exclusive(temporary, destination, attempt_written)
                            if external:
                                exported = external / name
                                validate_result_path(exported)
                                self.copy_exclusive(destination, exported, attempt_written)
                        except FileExistsError:
                            for path in attempt_written:path.unlink(missing_ok=True)
                            if registered:number+=1
                            if task_kind is None and not registered:
                                raise FileExistsError('같은 이름의 파일이 있어 결과를 저장하지 못했습니다.') from None
                            continue
                        except BaseException:
                            written.extend(attempt_written)
                            raise
                        written.extend(attempt_written)
                        if task_kind:
                            metadata.update(result_name_version=2, result_name=name, result_sequence=sequence,
                                result_task_kind=task_kind, result_named_at=stamp.isoformat())
                        if registered:
                            metadata.update(result_name_version=3,registered_result_title=title,result_name_index=number)
                        if external:
                            exports.append((exported,digest))
                            metadata.update(export_path=str(exported),output_directory=str(external))
                        break
                    temporary.unlink()
                    records.append(ResultRecord(id=result_id, job_id=job_id, path=str(destination),
                        media_type=artifact.media_type, size_bytes=size, sha256=digest, created_at=now(), metadata=metadata))
                # Reload so another ResultStore's earlier completed publication is retained.
                project = self.projects.get(project_id)
                project.results.extend(records)
                self.projects.save(project)
                self._job_exports[(project_id,job_id)]=exports
                return records
            except BaseException:
                for path in written:
                    path.unlink(missing_ok=True)
                raise

    def save_results(self,project_id,result_ids,directory):
        if not isinstance(result_ids,list) or not 1<=len(result_ids)<=100 or any(not isinstance(i,str) for i in result_ids) or len(set(result_ids))!=len(result_ids):
            raise ValueError('현재 프로젝트의 결과를 1~100개 선택하세요.')
        external=self.external_folder(directory)
        if external is None:raise ValueError('결과 저장 폴더를 지정하세요.')
        with self.projects.lock:
            project=self.projects.get(project_id)
            known={r.id:r for r in project.results}
            if any(i not in known for i in result_ids):raise ValueError('현재 프로젝트의 결과를 선택하세요.')
            base=(self.projects.directory(project_id)/'results').resolve()
            sources=[]
            for identity in result_ids:
                record=known[identity];source=Path(record.path).resolve(strict=True)
                source.relative_to(base)
                if not source.is_file():raise ValueError('결과 파일을 찾을 수 없습니다.')
                sources.append((record,source))
            external.mkdir(parents=True,exist_ok=True)
            written=[];saved=[]
            try:
                for record,source in sources:
                    if not self.matches_file(source, record.sha256, record.size_bytes):
                        raise ValueError('보관된 결과 파일 내용이 변경되어 저장하지 않았습니다.')
                    destination=external/result_basename(record)
                    number=record.metadata.get('result_name_index',0)
                    registered=record.metadata.get('result_name_version')==3 and supports_registered_name(record.metadata)
                    while True:
                        validate_result_path(destination)
                        try:
                            self.copy_exclusive(source,destination,written)
                            break
                        except FileExistsError:
                            if self.matches_file(destination,record.sha256,record.size_bytes):break
                            if not registered:
                                raise FileExistsError('같은 이름의 다른 파일이 있습니다. 다른 저장 폴더를 선택하세요.') from None
                            number+=1
                            destination=external/registered_basename(record.metadata['registered_result_title'],source.suffix.lower(),number,[external])
                    record.metadata={**record.metadata,'export_path':str(destination),'output_directory':str(external)}
                    saved.append({'id':record.id,'export_path':str(destination)})
                self.projects.save(project)
            except BaseException:
                for path in written:path.unlink(missing_ok=True)
                raise
            return saved

    def record_timing(self, project_id: str, job_id: str, timing: dict):
        """Persist the completed media/project publish boundary for every output.

        The timestamp is taken after publish returned. This small bookkeeping
        commit precedes the completed event; legacy/unrelated results stay intact.
        """
        import math
        seconds = timing.get('request_to_saved_seconds')
        if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not math.isfinite(seconds) or seconds < 0:
            raise ValueError('결과 생성 시간을 확인할 수 없습니다.')
        with self.projects.lock:
            project = self.projects.get(project_id)
            records = [record for record in project.results if record.job_id == job_id]
            if not records:
                raise ValueError('생성 시간을 기록할 결과를 찾을 수 없습니다.')
            for record in records:
                record.metadata = {**record.metadata, 'generation_timing': dict(timing)}
            self.projects.save(project)

    def remove_job_results(self, project_id: str, job_id: str):
        with self.projects.lock:
            project = self.projects.get(project_id)
            removed = [r for r in project.results if r.job_id == job_id]
            project.results = [r for r in project.results if r.job_id != job_id]
            self.projects.save(project)
            folder = (self.projects.directory(project_id) / "results").resolve()
            for result in removed:
                path = Path(result.path).resolve()
                path.relative_to(folder)
                path.unlink(missing_ok=True)
            for path,digest in self._job_exports.pop((project_id,job_id),[]):
                # A user replacement after publication is no longer our file.
                if path.is_file():
                    with path.open('rb') as handle:matches=hashlib.file_digest(handle,'sha256').hexdigest()==digest
                    if matches:path.unlink(missing_ok=True)
