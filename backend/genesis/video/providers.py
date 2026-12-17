"""Lightweight video providers; optional code is loaded only from an explicit addon root."""
import importlib.util
import hashlib
import json
import os
import math
import sys
from pathlib import Path
from threading import RLock
from genesis.runtime.generation import legacy_context
from genesis.runtime.engines import packaged_engines_root, engine_root

BUILTIN_ID = 'ltx-2.3'
BUNDLED_H3 = Path(__file__).with_name('minimax_h3')
BUILTIN_CAPABILITIES = {
    'input_mode': 'start_end', 'max_reference_images': 0, 'negative_prompt': True,
    'samplers': ['euler', 'heun'], 'duration': {'min': 1, 'default': 5},
    'fps': None, 'continuation': True, 'upscale': 2,
}


def upscale_parameters(caps, factor):
    limits = caps.get('upscale_range')
    if not math.isfinite(factor):
        raise ValueError('영상 업스케일 배율을 확인하세요.')
    if limits:
        if not limits['min'] <= factor <= limits['max']:
            raise ValueError('선택한 영상 모델의 업스케일 배율 범위를 확인하세요.')
    elif factor != caps.get('upscale', 2):
        raise ValueError('선택한 영상 모델은 이 업스케일 배율을 지원하지 않습니다.')
    return {'upscale_factor': factor, 'output_alignment': limits.get('alignment', 32) if limits else 32,
            'minimum_dimension': 32 if limits else 256}


class VideoProviders:
    def __init__(self, addon_root: Path | None = None, *, runtime=None, allow_addons=True):
        configured = addon_root if addon_root is not None else os.environ.get('GENESIS_VIDEO_ADDON_ROOT')
        internal = packaged_engines_root()
        self.addon_root = internal if internal is not None else Path(configured).resolve() if configured else None
        self._modules = {}
        self._lock = RLock()
        self.runtime = runtime if runtime is not None else legacy_context()
        self.allow_addons = allow_addons

    def _api_version(self, value):
        version = value.get('provider_api_version', 1)
        if type(version) is not int or version not in (1, 2):
            raise ValueError('지원하지 않는 영상 provider API 버전입니다.')
        if self.runtime.mode == 'common' and version != 2:
            raise ValueError('공통 생성 실행환경에는 provider API v2 추가 기능이 필요합니다.')
        return version

    def _readiness(self, value, model_root):
        version = self._api_version(value)
        module = self._module(value)
        return module.readiness(model_root, **({'runtime': self.runtime} if version == 2 else {}))

    def _addons(self):
        if not self.allow_addons:
            return {}
        if self.addon_root is None or not self.addon_root.is_dir():
            return {}
        paths = sorted(self.addon_root.glob('*/manifest.json'))
        if (self.addon_root / 'manifest.json').is_file():
            paths.insert(0, self.addon_root / 'manifest.json')
        found = {}
        for path in paths:
            try:
                value = json.loads(path.read_text(encoding='utf-8-sig'))
                if not isinstance(value, dict):
                    continue
                identity = value['id']
                if not isinstance(identity, str) or identity == BUILTIN_ID or identity in found:
                    continue
                if not isinstance(value.get('label'), str) or not isinstance(value.get('capabilities'), dict):
                    continue
                if identity == 'minimax-h3':
                    path = engine_root('h3') / 'manifest.json'
                    value = json.loads(path.read_text(encoding='utf-8-sig'))
                entry = (path.parent / value.get('entrypoint', 'provider.py')).resolve()
                if not entry.is_relative_to(path.parent.resolve()) or entry.suffix != '.py':
                    continue
                bundled_h3 = (identity == 'minimax-h3' and (BUNDLED_H3 / 'provider.py').is_file()
                              and (path.parent / 'settings.json').is_file()
                              and (path.parent / 'workflows/Minimax_H3_final.json').is_file())
                if bundled_h3:
                    value = {**value, 'provider_api_version': 2, 'capabilities': {
                        **value['capabilities'], 'first_pass_steps': {'min': 3, 'max': 7, 'default': 7, 'refine': 1}}}
                found[identity] = {**value, '_entry': entry, '_root': path.parent.resolve(), '_bundled_h3': bundled_h3}
                if bundled_h3:
                    found[identity]['capabilities'] = self._module(found[identity]).capabilities()
            except (OSError, ValueError, KeyError, TypeError):
                continue
        return found

    def get(self, identity):
        if identity == BUILTIN_ID:
            return {'id': BUILTIN_ID, 'label': 'LTX', 'capabilities': dict(BUILTIN_CAPABILITIES)}
        if not self.allow_addons:
            raise ValueError('기본 제네시스의 영상 생성은 LTX를 사용합니다.')
        value = self._addons().get(identity)
        if value is None:
            raise ValueError('선택한 영상 모델의 추가 기능이 설치되어 있지 않습니다: ' + str(identity))
        return {key: value[key] for key in ('id', 'label', 'capabilities')}

    def prompt_guide(self, identity):
        """Read only a manifest-owned guide; prompt writing never loads model code."""
        value = self._addons().get(identity)
        if value is None:
            raise ValueError('선택한 영상 모델의 추가 기능이 설치되어 있지 않습니다: ' + str(identity))
        relative = value.get('prompt_guide')
        if not isinstance(relative, str) or not relative:
            raise ValueError('선택한 영상 모델의 프롬프트 안내문이 없습니다.')
        base = value['_root']
        path = (base / relative).resolve()
        if Path(relative).is_absolute() or not path.is_relative_to(base):
            raise ValueError('영상 모델 프롬프트 안내문 경로를 확인하세요.')
        try:
            data = path.read_bytes()
            text = data.decode('utf-8-sig')
            if not text.strip():
                raise ValueError('empty guide')
        except (OSError, UnicodeError, ValueError):
            raise ValueError('영상 모델 프롬프트 안내문을 읽지 못했습니다.') from None
        sources = value.get('prompt_sources', [])
        return {'text': text, 'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data),
                'document': relative, 'sources': sources if isinstance(sources, list) else []}

    def _module(self, value):
        path = value['_entry']
        bundled = bool(value.get('_bundled_h3'))
        if bundled:
            path = BUNDLED_H3 / 'provider.py'
        # Re-check the manifest for every operation, so a removed addon cannot fall back.
        with self._lock:
            if not path.is_file():
                raise ValueError('영상 모델 추가 기능의 실행 파일이 없습니다.')
            stamp = (path.stat().st_mtime_ns, path.stat().st_size)
            cached = self._modules.get(path)
            if cached is not None and cached[0] == stamp:
                return cached[1]
            spec = importlib.util.spec_from_file_location('genesis_video_addon_' + value['id'].replace('-', '_'), path)
            if spec is None or spec.loader is None:
                raise ValueError('영상 모델 추가 기능을 읽을 수 없습니다.')
            module = importlib.util.module_from_spec(spec)
            sys.modules[spec.name] = module
            try:
                spec.loader.exec_module(module)
                if bundled:
                    module.ROOT = value['_root']
            except BaseException:
                sys.modules.pop(spec.name, None)
                raise
            self._modules[path] = (stamp, module)
            return module

    def catalog(self, model_root):
        from genesis.runtime.models import probe_video_models
        readiness = probe_video_models(Path(model_root)) if model_root else None
        missing = (*readiness.missing_models, *readiness.missing_support, *readiness.invalid_support) if readiness else ()
        result = [{**self.get(BUILTIN_ID), 'ready': bool(readiness and readiness.ready),
                   'reason': ', '.join(missing) if readiness else '모델 폴더를 설정하세요.'}]
        for value in self._addons().values():
            model = {key: value[key] for key in ('id', 'label', 'capabilities')}
            try:
                status = self._readiness(value, Path(model_root) if model_root else None)
                ready, reason = bool(status.get('ready')), str(status.get('reason', ''))
                if value['id'] == 'minimax-h3' and 'h3-workflow-engine' in status.get('missing_support', ()):
                    model['missing_support'] = ['h3-workflow-engine']
            except Exception as error:
                ready, reason = False, str(error)
            result.append({**model, 'ready': ready, 'reason': reason})
        return result

    def validate(self, request, *, require_references=True):
        option = self.get(request.model_id)
        caps = option['capabilities']
        selected_steps = request.h3_first_pass_steps
        step_range = caps.get('first_pass_steps')
        if selected_steps is not None and (not step_range or not step_range['min'] <= selected_steps <= step_range['max']):
            raise ValueError('선택한 영상 모델의 계산 단계 범위를 확인하세요.')
        refine = request.h3_refine_steps
        refine_range = caps.get('refine_steps')
        if refine is not None and (not refine_range or not refine_range['min'] <= refine <= refine_range['max']):
            raise ValueError('선택한 영상 모델의 2단계 계산 범위를 확인하세요.')
        upscale_parameters(caps, request.upscale_factor)
        duration = caps.get('duration', {})
        if not duration.get('min', 1) <= request.duration_seconds <= duration.get('max', float('inf')):
            raise ValueError('선택한 영상 모델의 지원 길이를 확인하세요.')
        if caps.get('fps') is not None and request.fps != caps['fps']:
            raise ValueError('선택한 영상 모델의 FPS를 확인하세요.')
        if request.sampler not in caps.get('samplers', ['euler']):
            raise ValueError('선택한 영상 모델이 지원하지 않는 샘플러입니다.')
        if not caps.get('negative_prompt', True) and request.negative_prompt:
            raise ValueError('선택한 영상 모델은 부정 프롬프트를 지원하지 않습니다.')
        refs = request.reference_image_paths
        audio = request.h3_audio_reference_ids
        if audio:
            audio_limit = caps.get('max_reference_audios', 0)
            if not audio_limit:
                raise ValueError('현재 MiniMax H3 실행환경은 참조 음성을 지원하지 않습니다. MiniGene 업데이트를 확인하세요.')
            if not refs:
                raise ValueError('참조 음성을 사용하려면 참조 사진을 한 장 이상 추가하세요.')
            if len(audio) > audio_limit:
                raise ValueError(f'참조 음성은 최대 {audio_limit}개까지 사용할 수 있습니다.')
        if caps.get('input_mode') == 'references':
            if request.start_image_path or request.end_image_path:
                raise ValueError('선택한 영상 모델에는 레퍼런스 사진을 사용하세요.')
            maximum = caps.get('max_reference_images', caps.get('max_references', 0))
            if require_references and len(refs) < caps.get('min_reference_images', 0):
                raise ValueError('선택한 영상 모델에 필요한 레퍼런스 사진을 추가하세요.')
            if len(refs) > maximum:
                raise ValueError('선택한 영상 모델의 레퍼런스 사진 수를 초과했습니다.')
        elif refs:
            raise ValueError('선택한 영상 모델은 레퍼런스 사진 목록을 지원하지 않습니다.')
        return option

    def build_service(self, request, model_root, workspace):
        self.validate(request)
        if request.model_id == BUILTIN_ID:
            from genesis.video.service import VideoService
            return VideoService(model_root=Path(model_root), workspace=Path(workspace))
        value = self._addons().get(request.model_id)
        if value is None:
            raise ValueError('선택한 영상 모델의 추가 기능이 제거됐습니다.')
        version = self._api_version(value)
        status = self._readiness(value, Path(model_root))
        if not status.get('ready'):
            raise ValueError(str(status.get('reason') or '영상 모델 추가 기능을 준비하세요.'))
        return self._module(value).build_service(Path(model_root), Path(workspace),
            **({'runtime': self.runtime} if version == 2 else {}))
