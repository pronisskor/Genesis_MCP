"""Delete one app-owned H3 video; never follow exports or another project's paths."""
import hashlib
import json
import os
from pathlib import Path
from uuid import uuid4


def delete_h3_result(projects, project_id, result_id):
    with projects.lock:
        folder = projects.root / project_id
        owned = projects.directory(project_id)
        if owned != folder.absolute() or owned.parent != projects.root:
            raise ValueError('프로젝트 저장 위치를 확인할 수 없어 삭제하지 않았습니다.')
        project = projects.get(project_id)
        if project.id != project_id:
            raise ValueError('프로젝트 기록과 저장 위치가 일치하지 않습니다.')
        result = next((row for row in project.results if row.id == result_id), None)
        if result is None:
            raise LookupError('삭제할 영상을 찾을 수 없습니다.')
        if (result.media_type != 'video/mp4' or result.metadata.get('model_id') != 'minimax-h3'
                or result.metadata.get('operation') not in (None, 'continue')):
            raise ValueError('MiniMax H3 생성 영상만 이 버튼으로 삭제할 수 있습니다.')
        base = owned / 'results'
        source = Path(result.path).absolute()
        if base.resolve() != base or source.resolve() != source or source.parent != base:
            raise ValueError('이 프로젝트가 소유한 영상 파일이 아니어서 삭제하지 않았습니다.')
        # A copied/legacy manifest must not grant deletion of a file still used elsewhere.
        for manifest in projects.root.glob('*/project.json'):
            data = json.loads(manifest.read_bytes())
            for row in data.get('results', []):
                if manifest.parent == owned and row.get('id') == result_id:
                    continue
                if Path(row['path']).resolve() == source:
                    raise ValueError('다른 결과에서도 사용하는 파일이어서 삭제하지 않았습니다.')
        exists = source.exists()
        if exists:
            if not source.is_file() or source.stat().st_size != result.size_bytes:
                raise ValueError('영상 파일이 생성 기록과 달라 삭제하지 않았습니다.')
            with source.open('rb') as handle:
                if hashlib.file_digest(handle, 'sha256').hexdigest() != result.sha256:
                    raise ValueError('영상 파일이 생성 기록과 달라 삭제하지 않았습니다.')
        original = project.model_copy(deep=True)
        staged = base / ('.h3-delete-' + uuid4().hex + '.tmp')
        moved = saved = False
        try:
            if exists:
                source.rename(staged)
                moved = True
            project.results = [row for row in project.results if row.id != result_id]
            projects.save(project)
            saved = True
            if moved:
                staged.unlink()
        except BaseException:
            if moved and staged.exists():
                staged.replace(source)
            if saved:
                projects.save(original)
            raise
        return {'deleted': True, 'result_id': result_id, 'project_id': project_id,
                'file_deleted': exists, 'external_copies_preserved': True}
