"""Bounded, revision-aware read views for the MiniGene H3 screen only."""
from collections import OrderedDict
import hashlib
import threading


class H3ProjectViews:
    def __init__(self, store, max_projects=8, max_bytes=32 * 1024 * 1024):
        self.store, self.max_projects, self.max_bytes = store, max_projects, max_bytes
        self.workspace = hashlib.sha256(str(store.root).casefold().encode()).hexdigest()[:24]
        self.lock = threading.RLock()
        self.cache = OrderedDict()

    def snapshot(self, project_id):
        path = self.store.directory(project_id) / 'project.json'
        stat = path.stat()
        revision = f'{stat.st_mtime_ns}:{stat.st_size}:{stat.st_ino}'
        with self.lock:
            hit = self.cache.get(project_id)
            if hit and hit['revision'] == revision:
                self.cache.move_to_end(project_id)
                return hit
        # Never hold the read-cache lock across another project's disk read.
        project = self.store.get(project_id)
        if project.id != project_id:
            raise ValueError('프로젝트 기록과 폴더가 일치하지 않습니다.')
        after = path.stat()
        after_revision = f'{after.st_mtime_ns}:{after.st_size}:{after.st_ino}'
        if after_revision != revision:
            return self.snapshot(project_id)
        h3 = [row for row in project.results if row.media_type == 'video/mp4' and row.metadata.get('model_id') == 'minimax-h3']
        h3_ids = {row.id for row in h3}
        hit = {'revision': revision, 'project': project, 'bytes': stat.st_size,
               'results': {row.id: row for row in project.results}, 'h3': h3,
               'other': [row for row in project.results if row.id not in h3_ids],
               'order': {row.id: n for n, row in enumerate(project.results)}}
        with self.lock:
            self.cache[project_id] = hit
            self.cache.move_to_end(project_id)
            while len(self.cache) > self.max_projects or (len(self.cache) > 1 and sum(v['bytes'] for v in self.cache.values()) > self.max_bytes):
                self.cache.popitem(last=False)
        return hit

    def view(self, project_id, offset=0, limit=24):
        hit = self.snapshot(project_id)
        project = hit['project']
        value = project.model_dump(mode='json', exclude={'results'})
        end = max(0, len(hit['h3']) - offset)
        rows = hit['h3'][max(0, end-limit):end] + hit['other']
        # Shared image/LTX results retain their full existing presentation.
        if any(row.media_type.startswith('video/') for row in hit['other']):
            rows = project.results
        if limit == 0:
            rows = []
        value['results'] = [row.model_dump(mode='json') for row in sorted(rows, key=lambda row: hit['order'][row.id])]
        value.update(h3_results_total=len(hit['h3']), h3_results_offset=offset,
                     h3_revision=hit['revision'])
        return value

    def summaries(self):
        values = []
        if self.store.root.exists():
            for path in self.store.root.glob('*/project.json'):
                values.append(self.view(path.parent.name, limit=0))
        return {'workspace': self.workspace,
                'projects': sorted(values, key=lambda p: p['updated_at'], reverse=True)}


def project_views(app):
    # create_app calls this once; the fallback also supports existing route tests.
    cache = getattr(app.state, 'h3_project_views', None)
    if cache is None:
        cache = H3ProjectViews(app.state.projects)
        app.state.h3_project_views = cache
    return cache
