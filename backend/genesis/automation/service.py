"""App-owned effects and project lifecycle, without an LLM, login or chat store."""
import threading
from genesis.automation.actions import AppActions
from genesis.automation.errors import OperationBusyError


class AutomationService:
    def __init__(self, projects, queue, jobs, *, output_preferences=None, results=None, video_providers=None):
        self.projects, self.queue, self.jobs = projects, queue, jobs
        self.actions = AppActions(projects, queue, jobs, output_preferences=output_preferences,
                                  results=results, video_providers=video_providers)
        self.materials = self.actions.materials
        # A host transaction may defer a destructive/settings effect until it
        # releases its current app-state snapshot. This is not an LLM lease.
        self.transaction_lock = threading.Lock()

    def delete_project(self, project_id):
        if not self.transaction_lock.acquire(blocking=False):
            raise OperationBusyError('현재 앱 작업이 끝난 뒤 프로젝트를 삭제하세요.')
        try:
            with self.queue.lock, self.jobs.lock, self.projects.lock:
                if self.queue.active_project or self.jobs.active_id or self.jobs.sequence_id:
                    raise OperationBusyError('생성 작업이 끝난 뒤 프로젝트를 삭제하세요.')
                self.projects.delete(project_id)
                if self.jobs.ledger is not None:
                    self.jobs.ledger.forget_project(project_id)
                self.queue.store.cache.pop(project_id, None)
                for job_id in [key for key, job in self.jobs.jobs.items() if job.project_id == project_id]:
                    self.jobs.jobs.pop(job_id)
                    self.jobs.cancels.pop(job_id, None)
        finally:
            self.transaction_lock.release()
