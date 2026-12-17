"""Admission and final receipts for standalone jobs as well as workflow jobs."""
import json
from genesis.contracts.jobs import JobSnapshot
from genesis.storage.projects import now
from genesis.workflows.store import Database, encoded


class JobLedger(Database):
    def find(self, submission_key, digest=None):
        if not submission_key:
            return None
        with self.transaction() as db:
            row = db.execute('SELECT fingerprint,body FROM jobs WHERE submission_key=?', (submission_key,)).fetchone()
        if not row:
            return None
        if digest is not None and row[0] != digest:
            raise ValueError('같은 생성 접수 키에 다른 요청을 사용할 수 없습니다.')
        return json.loads(row[1])

    def admit(self, job, *, submission_key, digest, owner, request, output_directory=None):
        record = {'job': job.model_dump(mode='json'), 'submission_key': submission_key,
            'owner': owner, 'request': request, 'output_directory': output_directory,
            'lifecycle': job.state, 'event_id': None}
        with self.transaction() as db:
            db.execute('INSERT INTO jobs VALUES (?,?,?,?)', (job.id, submission_key, digest, encoded(record)))

    def save(self, job):
        with self.transaction() as db:
            row = db.execute('SELECT body FROM jobs WHERE id=?', (job.id,)).fetchone()
            if row is None:
                raise KeyError(job.id)
            record = json.loads(row[0])
            record['job'] = job.model_dump(mode='json')
            record['lifecycle'] = 'interrupted' if job.phase == 'interrupted' else job.state
            if job.state in {'completed', 'failed', 'cancelled'}:
                record['event_id'] = 'job:' + job.id + ':terminal'
            db.execute('UPDATE jobs SET body=? WHERE id=?', (encoded(record), job.id))

    def get(self, identity):
        return self.record('jobs', identity)

    def all(self):
        return self.records('jobs')

    def forget_project(self, project_id):
        """Forget only terminal jobs belonging to an explicitly deleted project."""
        with self.transaction() as db:
            rows = db.execute('SELECT id,body FROM jobs').fetchall()
            owned = [identity for identity, body in rows
                     if (job := json.loads(body)['job'])['project_id'] == project_id
                     and job['state'] in {'completed', 'failed', 'cancelled'}]
            db.executemany('DELETE FROM jobs WHERE id=?', ((identity,) for identity in owned))

    def _published_outputs(self, job, projects):
        from pathlib import Path
        from genesis.contracts.projects import ProjectRecord
        from genesis.storage.projects import safe_id
        from genesis.storage.results import ResultStore
        try:
            if projects is not None:
                project=projects.get(job.project_id)
                folder=(projects.directory(job.project_id)/'results').resolve()
            else:
                directory=self.root/'projects'/safe_id(job.project_id)
                path=directory/'project.json'
                if not path.is_file():return []
                project=ProjectRecord.model_validate_json(path.read_text(encoding='utf-8'))
                folder=(directory/'results').resolve()
            found=[]
            for record in project.results:
                if record.job_id!=job.id:continue
                path=Path(record.path).resolve(strict=True)
                if path.is_relative_to(folder) and ResultStore.matches_file(path,record.sha256,record.size_bytes):
                    found.append(record)
            return found
        except (OSError,ValueError,KeyError):
            # Unverifiable media never upgrades an interrupted attempt to success.
            return []

    def recover(self, *, projects=None):
        for record in self.all():
            job = JobSnapshot.model_validate(record['job'])
            if job.state not in {'completed', 'failed', 'cancelled'}:
                published=self._published_outputs(job,projects)
                if published:
                    job.output_ids=[item.id for item in published]
                    timing=published[0].metadata.get('generation_timing',{})
                    job.saved_at=timing.get('saved_at')
                    job.elapsed_seconds=timing.get('request_to_saved_seconds',job.elapsed_seconds)
                job.state = 'failed'
                job.phase = 'interrupted'
                job.error = '앱 종료로 실행이 중단됐습니다. 저장 결과와 실행 기록을 확인하기 전에는 반복하지 않습니다.'
                job.finished_at = now()
                self.save(job)
