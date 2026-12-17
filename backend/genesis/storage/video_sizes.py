"""Only admitted, fixed video sizes become defaults; no production text is stored."""
from copy import deepcopy
from datetime import datetime
import json
from pathlib import Path
import re
import threading

from genesis.contracts.requests import ResolutionRequest
from genesis.resolution import resolve_resolution


class VideoSizeDefaultsStore:
    def __init__(self, root: Path):
        self.root = Path(root).resolve()
        self.path = self.root/'video-size-defaults.json'
        self.lock = threading.RLock()
        self._history = None

    @staticmethod
    def fixed_size(resolution, factor=2, model_id='ltx-2.3'):
        resolution = ResolutionRequest.model_validate(resolution)
        if resolution.source_size_auto or resolution.ratio_basis != 'video':
            return None
        if model_id == 'ltx-2.3' and factor != 2:
            raise ValueError('LTX size defaults require the supported upscale factor')
        resolve_resolution(resolution, upscale_factor=factor)
        resolution.source_size_explicit = False
        return {'resolution': resolution.model_dump(mode='json'), 'upscale_factor': factor}

    @staticmethod
    def read(path):
        try:
            value = json.loads(path.read_text(encoding='utf-8'))
            return value if isinstance(value, dict) else {}
        except (OSError, ValueError):
            return {}

    def saved(self):
        raw = self.read(self.path)
        models = raw.get('models', {}) if raw.get('schema') == 1 else {}
        clean = {}
        if isinstance(models, dict):
            for model_id, value in models.items():
                if not isinstance(model_id, str) or not isinstance(value, dict):
                    continue
                try:
                    size = self.fixed_size(value.get('resolution'), value.get('upscale_factor', 2), model_id)
                    if size is not None:
                        clean[model_id] = size
                except (TypeError, ValueError, OverflowError):
                    continue
        return clean

    def historical(self):
        if self._history is not None:
            return self._history
        latest = {}
        # Read raw records, rather than ProjectStore.get(), to avoid recursive
        # normalization and to leave old project files byte-for-byte intact.
        for path in (self.root/'projects').glob('*/project.json'):
            project = self.read(path)
            results = project.get('results', [])
            if not isinstance(results, list):
                continue
            for result in results:
                if not isinstance(result, dict) or result.get('media_type') != 'video/mp4':
                    continue
                job_id = result.get('job_id')
                if not isinstance(job_id, str) or not re.fullmatch(r'[a-f0-9]{32}', job_id):
                    continue
                record = self.read(self.root/'logs'/'video-jobs'/(job_id+'.json'))
                job, request = record.get('job', {}), record.get('request', {})
                if not isinstance(job, dict) or not isinstance(request, dict):
                    continue
                if (job.get('id') != job_id or job.get('project_id') != project.get('id')
                        or job.get('kind') != 'video' or job.get('state') != 'completed'):
                    continue
                if 'output_ids' in job and (not isinstance(job['output_ids'], list) or result.get('id') not in job['output_ids']):
                    continue
                metadata = result.get('metadata', {})
                if not isinstance(metadata, dict):
                    continue
                model_id = metadata.get('model_id', 'ltx-2.3')
                if not isinstance(model_id, str):
                    continue
                try:
                    size = self.fixed_size(request.get('resolution'), metadata.get('upscale_factor', 2), model_id)
                    stamp = datetime.fromisoformat(job.get('finished_at') or result['created_at']).timestamp()
                except (KeyError, TypeError, ValueError, OverflowError):
                    continue
                if size is not None and stamp > latest.get(model_id, (float('-inf'),))[0]:
                    latest[model_id] = (stamp, size)
        self._history = {model: size for model, (_, size) in latest.items()}
        return self._history

    def for_model(self, model_id='ltx-2.3'):
        with self.lock:
            saved = self.saved()
            size = saved.get(model_id)
            if size is None:
                size = self.historical().get(model_id)
            if size is None:
                size = self.fixed_size(ResolutionRequest(), model_id=model_id)
            return deepcopy(size)

    def remember(self, request):
        size = self.fixed_size(request.resolution, request.upscale_factor, request.model_id)
        if size is None:
            return
        from genesis.storage.projects import atomic_json
        with self.lock:
            models = self.saved()
            models[request.model_id] = size
            atomic_json(self.path, {'schema': 1, 'models': models})
