from genesis.contracts.projects import ProjectRecord
from genesis.storage.projects import ProjectStore, atomic_json, now

APP_AGENT_PROJECT_ID = 'app-agent-workspace'


class AgentProjectStore(ProjectStore):
    """Keep the app conversation outside the user's project inventory."""
    def directory(self, project_id):
        if project_id == APP_AGENT_PROJECT_ID:
            return self.root.parent / 'agent-workspace'
        return super().directory(project_id)

    def get(self, project_id):
        if project_id != APP_AGENT_PROJECT_ID:
            return super().get(project_id)
        with self.lock:
            path = self.directory(project_id) / 'project.json'
            if not path.exists():
                stamp = now()
                atomic_json(path, ProjectRecord(id=project_id, name='Genesis', created_at=stamp,
                                                updated_at=stamp).model_dump(mode='json'))
            record = ProjectRecord.model_validate_json(path.read_text(encoding='utf-8'))
            if record.id != APP_AGENT_PROJECT_ID:
                raise ValueError('앱 대화 저장 공간을 확인하세요.')
            return record

    def rename(self, project_id, name):
        if project_id == APP_AGENT_PROJECT_ID:
            raise ValueError('앱 대화 공간은 프로젝트 이름 변경 대상이 아닙니다.')
        return super().rename(project_id, name)

    def delete(self, project_id):
        if project_id == APP_AGENT_PROJECT_ID:
            raise ValueError('앱 대화 공간은 프로젝트 삭제 대상이 아닙니다.')
        return super().delete(project_id)
