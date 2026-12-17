"""Persist commands before delivery; only their owning consumer may acknowledge."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import threading
from uuid import uuid4
from genesis.storage.projects import atomic_json, now
from genesis.operations.contracts import public_value

TERMINAL = {'completed', 'failed', 'cancelled', 'interrupted'}


class DesktopCommandQueue:
    def __init__(self, data_root):
        self.path = Path(data_root) / 'operations' / 'desktop.json'
        self.lock = threading.RLock()
        self.callbacks = []
        self.commands = json.loads(self.path.read_text(encoding='utf-8')) if self.path.exists() else {}
        # A delivered but unacknowledged external side effect cannot be replayed.
        changed = False
        for row in self.commands.values():
            if row['state'] in {'claimed','host_pending','waiting_user'}:
                row.update(state='interrupted', error='앱 종료 전에 처리 결과가 확인되지 않았습니다.')
                changed = True
        if changed:
            self._save()

    def _save(self):
        atomic_json(self.path, self.commands)

    def enqueue(self, project_id, operation_id, arguments, *, invocation_id, expected_ui_revision=None):
        return self._enqueue(project_id,operation_id,arguments,invocation_id=invocation_id,
                             expected_ui_revision=expected_ui_revision,host=False)

    def enqueue_host(self,project_id,operation_id,arguments,*,invocation_id):
        return self._enqueue(project_id,operation_id,arguments,invocation_id=invocation_id,
                             expected_ui_revision=None,host=True)

    def _enqueue(self,project_id,operation_id,arguments,*,invocation_id,expected_ui_revision,host):
        identity = {'project_id': project_id, 'operation_id': operation_id, 'arguments': arguments,
                    'expected_ui_revision': expected_ui_revision,'host_owned':host}
        digest = hashlib.sha256(json.dumps(identity, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        with self.lock:
            previous = next((c for c in self.commands.values() if c['invocation_id'] == invocation_id), None)
            if previous:
                if previous['digest'] != digest:
                    raise ValueError('같은 실행 ID에 다른 화면 작업을 넣을 수 없습니다.')
                return self._public(previous)
            row = dict(identity, command_id=uuid4().hex, invocation_id=invocation_id, state='host_pending' if host else 'pending',
                       digest=digest, created_at=now(), consumer_id='genesis-backend' if host else None)
            self.commands[row['command_id']] = row
            self._save()
            return self._public(row)

    @staticmethod
    def _public(row):
        return deepcopy({k: v for k, v in row.items() if k != 'digest'})

    def get(self, command_id):
        with self.lock:
            if command_id not in self.commands:
                raise ValueError('화면 작업을 찾을 수 없습니다.')
            return self._public(self.commands[command_id])

    def begin_host(self,command_id):
        with self.lock:
            row=self.commands[command_id]
            if row['state']=='cancelled':return False
            if row['state']!='host_pending' or row.get('consumer_id')!='genesis-backend':
                raise ValueError('백엔드 후속 작업의 실행 상태를 확인하세요.')
            row['state']='claimed';self._save()
            return True

    def claim(self, consumer_id):
        if not isinstance(consumer_id, str) or not 1 <= len(consumer_id) <= 240:
            raise ValueError('화면 소비자 ID를 확인하세요.')
        with self.lock:
            rows = [r for r in self.commands.values() if not r.get('host_owned',False) and
                (r['state']=='pending' or r['state'] in {'claimed','waiting_user'} and
                 r.get('consumer_id')==consumer_id and r.get('consumer_id')!='genesis-backend')][:20]
            changed=False
            for row in rows:
                if row['state']=='pending':
                    row.update(state='claimed', consumer_id=consumer_id)
                    changed=True
            if changed:
                self._save()
            return [self._public(r) for r in rows]

    def ack(self, command_id, *, consumer_id, state, result=None, error=None, ui_revision=None):
        if state not in TERMINAL | {'waiting_user'}:
            raise ValueError('화면 처리 상태를 확인하세요.')
        if result is not None and not isinstance(result, dict):
            raise ValueError('화면 처리 결과는 객체여야 합니다.')
        with self.lock:
            row = self.commands.get(command_id)
            if not row or row.get('consumer_id') != consumer_id:
                raise ValueError('이 화면 작업을 받은 소비자만 결과를 제출할 수 있습니다.')
            expected = row.get('expected_ui_revision')
            if expected is not None and (type(ui_revision) is not int or ui_revision < expected):
                raise ValueError('화면 상태가 오래되어 작업 결과를 적용하지 않았습니다.')
            update = dict(state=state, result=public_value(result or {}), error=error)
            if row['state'] in TERMINAL:
                if any(row.get(k) != v for k, v in update.items()):
                    raise ValueError('완료된 화면 작업의 결과를 바꿀 수 없습니다.')
                return self._public(row)
            row.update(update, ui_revision=ui_revision, updated_at=now())
            self._save()
            receipt = self._public(row)
            callbacks = list(self.callbacks) if state in TERMINAL else []
        for callback in callbacks:
            try:
                callback(deepcopy(receipt))
            except Exception:
                # The persisted receipt is authoritative even if a listener fails.
                pass
        return receipt

    def subscribe_terminal(self, callback):
        with self.lock:
            self.callbacks.append(callback)
        def unsubscribe():
            with self.lock:
                if callback in self.callbacks:
                    self.callbacks.remove(callback)
        return unsubscribe

    def cancel(self, command_id, reason=None):
        with self.lock:
            row = self.commands.get(command_id)
            if not row:
                raise ValueError('화면 작업을 찾을 수 없습니다.')
            if row['state'] in TERMINAL:
                return self._public(row)
            if row['state'] in {'pending','host_pending'}:
                row.update(state='cancelled', result={}, error=reason or '화면 작업을 실행 전에 취소했습니다.')
                callbacks = list(self.callbacks)
            else:
                row.update(cancel_requested=True, error=reason or '이미 전달된 화면 작업의 실제 처리 결과를 확인해야 합니다.')
                callbacks = []
            self._save()
            receipt = self._public(row)
        for callback in callbacks:
            try:
                callback(deepcopy(receipt))
            except Exception:
                pass
        return receipt
