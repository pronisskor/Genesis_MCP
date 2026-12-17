"""One app request owns its stop signal; media jobs have a separate lifecycle."""
from collections import OrderedDict
from contextlib import contextmanager
from contextvars import ContextVar, copy_context
import threading
import time


class TurnCancelled(Exception):
    """A human stopped this request, rather than a provider or scope failure."""


class TurnToken:
    def __init__(self):
        self.cancelled = threading.Event()
        self.resource_lock = threading.Lock()
        self.resources = set()

    def check(self):
        if self.cancelled.is_set():
            raise TurnCancelled()

    def wait_owned(self):
        deadline = time.monotonic() + 5
        while True:
            with self.resource_lock:
                resources = list(self.resources)
            if not resources:return
            remaining = deadline - time.monotonic()
            if remaining <= 0:return
            resources[0].wait(remaining)


current_token = ContextVar('genesis_automation_request', default=None)


def checkpoint():
    token = current_token.get()
    if token is not None:
        token.check()


@contextmanager
def owned_resource():
    token=current_token.get()
    done=threading.Event()
    if token is not None:
        with token.resource_lock:
            token.check()
            token.resources.add(done)
    try:
        checkpoint()
        yield
    finally:
        done.set()
        if token is not None:
            with token.resource_lock:token.resources.discard(done)


def interruptible(call):
    """Detach only provider waits, never a function that can mutate the app."""
    token = current_token.get()
    if token is None:
        return call()
    token.check()
    done = threading.Event()
    result = {}
    context = copy_context()

    def worker():
        try:
            result['value'] = context.run(call)
        except BaseException as error:
            result['error'] = error
        finally:
            done.set()

    threading.Thread(target=worker, daemon=True, name='genesis-provider-wait').start()
    while not done.wait(.05):
        if token.cancelled.is_set():
            # A CLI owns files/processes in the turn workspace. Wait for those
            # resources to drain before deleting it; HTTP waits own no such files.
            token.wait_owned()
            token.check()
    token.check()
    if 'error' in result:
        raise result['error']
    return result['value']


class TurnRegistry:
    def __init__(self):
        self.lock = threading.Lock()
        self.active = {}
        self.pending = OrderedDict()

    @contextmanager
    def turn(self, project_id, request_id):
        identity = (project_id, request_id)
        token = TurnToken()
        with self.lock:
            if identity in self.pending:
                self.pending.pop(identity)
                token.cancelled.set()
            # Duplicate requests must never replace the original request's signal.
            if identity in self.active:
                from genesis.automation.errors import OperationBusyError
                raise OperationBusyError('같은 앱 요청을 처리 중입니다.')
            self.active[identity] = token
        binding = current_token.set(token)
        try:
            yield token
        finally:
            current_token.reset(binding)
            with self.lock:
                if self.active.get(identity) is token:
                    self.active.pop(identity)

    def stop(self, project_id, request_id, *, pending=True):
        identity = (project_id, request_id)
        with self.lock:
            token = self.active.get(identity)
            if token is not None:
                token.cancelled.set()
                return True
            if not pending:
                return False
            self.pending[identity] = True
            self.pending.move_to_end(identity)
            while len(self.pending) > 256:
                self.pending.popitem(last=False)
            return False
