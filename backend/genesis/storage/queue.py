import threading
import json
from genesis.contracts.queue import QueueRecord
from genesis.storage.projects import atomic_json, now


class QueueStore:
    def __init__(self, projects):
        self.projects = projects
        self.lock = threading.RLock()
        self.cache = {}

    def get(self, project_id):
        with self.lock:
            self.projects.get(project_id)
            if project_id not in self.cache:
                path = self.projects.directory(project_id) / 'queue.json'
                migrated = False
                if path.exists():
                    original = path.read_bytes()
                    raw = json.loads(original)
                    from genesis.storage.image_retirement import draft, archive
                    items = []
                    for item in raw.get('items', []):
                        if item.get('kind') == 'image':
                            request = item.get('request', {})
                            if request.get('model_id') == 'qwen-image-2.1':
                                migrated = True
                                continue
                            cleaned = draft(request)
                            if cleaned != request:
                                item = {**item, 'request': cleaned}
                                migrated = True
                        items.append(item)
                    value = QueueRecord.model_validate({**raw, 'items': items})
                else:
                    value = QueueRecord(project_id=project_id)
                if value.project_id != project_id:
                    raise ValueError('목록의 프로젝트가 일치하지 않습니다.')
                if migrated:
                    archive(path, original)
                    value.current_job = None
                    if value.state in {'running', 'stopping'}:
                        value.state = 'paused'
                recovered = value.state in {'running', 'stopping'}
                for item in value.items:
                    if item.state == 'running':
                        item.state = 'interrupted'
                        item.error = '앱 종료로 중단됐습니다. 다시 실행할 수 있습니다.'
                        recovered = True
                if recovered:
                    value.state = 'paused'
                if recovered or migrated:
                    self.save(value)
                self.cache[project_id] = value
            return self.cache[project_id].model_copy(deep=True)

    def save(self, value):
        with self.lock:
            value = value.model_copy(deep=True)
            value.current_job = None
            value.updated_at = now()
            atomic_json(self.projects.directory(value.project_id) / 'queue.json', value.model_dump(mode='json'))
            self.cache[value.project_id] = value
