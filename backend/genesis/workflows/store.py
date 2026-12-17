"""Small transactional records; no GPU, model or background work on construction."""
from contextlib import contextmanager
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sqlite3
from uuid import uuid4

from genesis.storage.projects import now, safe_id


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(',', ':'))


def fingerprint(value):
    return hashlib.sha256(encoded(value).encode('utf-8')).hexdigest()


class Database:
    def __init__(self, data_root):
        self.root = Path(data_root).resolve()
        self.path = self.root / 'workflows' / 'state.sqlite3'
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.transaction() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS workflows (
                    id TEXT PRIMARY KEY, project_id TEXT NOT NULL, request_id TEXT NOT NULL,
                    fingerprint TEXT NOT NULL, body TEXT NOT NULL,
                    UNIQUE(project_id,request_id));
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY, submission_key TEXT UNIQUE,
                    fingerprint TEXT NOT NULL, body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS queue_runs (
                    id TEXT PRIMARY KEY, project_id TEXT NOT NULL, submission_key TEXT UNIQUE,
                    fingerprint TEXT NOT NULL, body TEXT NOT NULL);
            ''')

    @contextmanager
    def transaction(self):
        db = sqlite3.connect(self.path, timeout=15)
        try:
            db.execute('PRAGMA synchronous=FULL')
            with db:
                yield db
        finally:
            db.close()

    def record(self, table, identity):
        with self.transaction() as db:
            row = db.execute(f'SELECT body FROM {table} WHERE id=?', (identity,)).fetchone()
        if row is None:
            raise KeyError(identity)
        return json.loads(row[0])

    def records(self, table):
        with self.transaction() as db:
            rows = db.execute(f'SELECT body FROM {table} ORDER BY rowid').fetchall()
        return [json.loads(row[0]) for row in rows]


class WorkflowStore(Database):
    def create(self, project_id, plan, *, request_id, authorization, ui_context=None):
        safe_id(project_id); safe_id(request_id)
        digest = fingerprint(plan)
        with self.transaction() as db:
            previous = db.execute('SELECT fingerprint,body FROM workflows WHERE project_id=? AND request_id=?',
                                  (project_id, request_id)).fetchone()
            if previous:
                if previous[0] != digest:
                    raise ValueError('같은 요청 ID에는 같은 작업 계획만 사용할 수 있습니다.')
                return json.loads(previous[1]), False
            stamp = now()
            value = {'id': uuid4().hex, 'project_id': project_id, 'request_id': request_id,
                'state': 'queued', 'current_step_id': None, 'error': None,
                'created_at': stamp, 'updated_at': stamp, 'steps': deepcopy(plan['steps']),
                '_authorization': deepcopy(authorization), '_ui_context': deepcopy(ui_context or {}),
                '_cancel_requested': False}
            for step in value['steps']:
                step.update(state='queued', attempt=0, invocation_id=None, effect_key=None, result=None, outputs={}, error=None)
            db.execute('INSERT INTO workflows VALUES (?,?,?,?,?)',
                (value['id'], project_id, request_id, digest, encoded(value)))
        return value, True

    def get(self, project_id, workflow_id):
        value = self.record('workflows', safe_id(workflow_id))
        if value['project_id'] != project_id:
            raise KeyError(workflow_id)
        return value

    def list(self, project_id=None):
        return [v for v in self.records('workflows') if project_id is None or v['project_id'] == project_id]

    def save(self, value):
        value['updated_at'] = now()
        with self.transaction() as db:
            cursor = db.execute('UPDATE workflows SET body=? WHERE id=? AND project_id=?',
                (encoded(value), value['id'], value['project_id']))
            if cursor.rowcount != 1:
                raise KeyError(value['id'])


class QueueRunStore(Database):
    def find(self, submission_key, digest=None):
        if not submission_key:
            return None
        with self.transaction() as db:
            row = db.execute('SELECT fingerprint,body FROM queue_runs WHERE submission_key=?', (submission_key,)).fetchone()
        if not row:
            return None
        if digest is not None and digest != row[0]:
            raise ValueError('같은 목록 접수 키에 다른 요청을 사용할 수 없습니다.')
        return json.loads(row[1])

    def create(self, value, submission_key, digest):
        with self.transaction() as db:
            db.execute('INSERT INTO queue_runs VALUES (?,?,?,?,?)',
                (value['queue_run_id'], value['project_id'], submission_key, digest, encoded(value)))

    def get(self, identity):
        return self.record('queue_runs', safe_id(identity))

    def save(self, value):
        with self.transaction() as db:
            db.execute('UPDATE queue_runs SET body=? WHERE id=?', (encoded(value), value['queue_run_id']))

    def recover(self):
        for value in self.records('queue_runs'):
            if value['state'] in {'running', 'stopping'}:
                value.update(state='interrupted', error='앱 종료로 목록 실행이 중단됐습니다.', finished_at=now())
                self.save(value)
