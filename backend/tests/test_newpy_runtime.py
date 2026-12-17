import hashlib
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest


def h3_module(name):
    file = Path(__file__).resolve().parents[2] / 'addons/minimax-h3' / (name + '.py')
    spec = importlib.util.spec_from_file_location('newpy_test_' + name, file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_h3_provider_passes_the_selected_interpreter_to_the_real_service(tmp_path, monkeypatch):
    provider = h3_module('provider')
    runtime = object()
    constructor = Mock(return_value=object())
    monkeypatch.setattr(provider, '_workflow_engine', lambda: tmp_path)
    monkeypatch.setattr(provider, '_legacy', lambda: SimpleNamespace(model_directory=lambda root: root))
    monkeypatch.setattr(provider, '_module', lambda name: SimpleNamespace(H3Service=constructor))
    provider.build_service(tmp_path, tmp_path / 'work', runtime=runtime)
    assert constructor.call_args.kwargs['runtime'] is runtime


def test_common_python_takes_priority_over_a_preserved_legacy_workflow_runtime(tmp_path, monkeypatch):
    identity = h3_module('runtime_identity')
    (tmp_path / identity.WORKFLOW_IDENTITY).write_text('{}')
    selected = SimpleNamespace(mode='common', python_executable=tmp_path / 'common/python.exe',
                               runtime_root=tmp_path / 'common', identity_path=tmp_path / 'common/generation-runtime.json',
                               identity_sha256='1' * 64)
    monkeypatch.setattr(identity, 'validate_runtime', lambda value: selected)
    monkeypatch.setattr(identity, 'context_dict', lambda value: {'mode': 'common'})
    monkeypatch.setattr(identity, 'confined', lambda root, name: root / name)
    command = identity.child_command(tmp_path, selected)
    assert command[0] == str(selected.python_executable)
    assert '--child' in command
    assert '--workflow-child' not in command


def test_engine_dependencies_reject_changed_files(tmp_path):
    from genesis.runtime.engine_packages import engine_packages
    root = tmp_path / 'engine-dependencies/h3'
    root.mkdir(parents=True)
    file = root / 'dependency.py'
    file.write_bytes(b'original')
    inventory = root / 'FILES.sha256'
    inventory.write_text(hashlib.sha256(file.read_bytes()).hexdigest() + '  dependency.py\n')
    manifest = {'engine_dependencies': {'h3': {'path': 'engine-dependencies/h3',
                'inventory_sha256': hashlib.sha256(inventory.read_bytes()).hexdigest()}}}
    (tmp_path / 'generation-runtime.json').write_text(json.dumps(manifest))
    assert engine_packages(tmp_path, 'h3') == root
    file.write_bytes(b'changed')
    with pytest.raises(ValueError, match='dependency'):
        engine_packages(tmp_path, 'h3')


def test_common_speech_readiness_uses_models_and_selected_packages_without_another_python(tmp_path, monkeypatch):
    from genesis.tts import runtime
    selected = SimpleNamespace(mode='common')
    monkeypatch.setattr(runtime, 'engine_packages', lambda root, name, **kwargs: tmp_path / 'dependencies')
    selected.runtime_root = tmp_path
    (tmp_path / 'model').mkdir()
    for name in runtime.MODEL_FILES:
        (tmp_path / 'model' / name).touch()
    assert runtime.ready(tmp_path, runtime=selected)
    assert not (tmp_path / '.venv').exists()


def test_speech_worker_uses_the_same_selected_python(tmp_path, monkeypatch):
    from genesis.tts import service
    selected = SimpleNamespace(mode='common', python_executable=str(tmp_path / 'common/python.exe'), runtime_root=str(tmp_path))
    monkeypatch.setattr(service, 'validate_runtime_context', lambda value: selected)
    monkeypatch.setattr(service, 'engine_packages', lambda root, name: tmp_path / 'deps')
    speech = service.SpeechService(tmp_path / 'data', Mock(), Mock(), runtime_root=tmp_path / 'speech', generation_runtime=selected)
    try:
        command = speech._command(tmp_path / 'request.json')
        assert command[0] == selected.python_executable
        assert '-I' in command
        assert str(tmp_path / 'deps') in command
        assert not any('.venv' in argument for argument in command)
    finally:
        speech.shutdown()


def test_common_speech_installer_only_downloads_models_without_creating_another_python(tmp_path, monkeypatch):
    import sys
    from genesis.tts import installer, runtime
    from genesis.runtime import generation, engine_packages as packages
    selected = SimpleNamespace(mode='common', python_executable=str(tmp_path / 'common/python.exe'), runtime_root=tmp_path)
    monkeypatch.setattr(generation, 'validate_runtime_context', lambda value: selected)
    monkeypatch.setattr(packages, 'engine_packages', lambda root, name, **kwargs: tmp_path / 'deps')
    monkeypatch.setattr(runtime, 'engine_packages', lambda root, name, **kwargs: tmp_path / 'deps')
    monkeypatch.setitem(sys.modules, 'runtime', runtime)
    (tmp_path / 'model').mkdir()
    for name in runtime.MODEL_FILES:
        (tmp_path / 'model' / name).touch()
    run = Mock()
    monkeypatch.setattr(installer.subprocess, 'run', run)
    assert installer.install(tmp_path, {'mode': 'common'}) == 0
    assert run.call_count == 1
    command = run.call_args.args[0]
    assert command[0] == selected.python_executable
    assert not any('uv.exe' in argument or '.venv' in argument for argument in command)
    assert not (tmp_path / '.venv').exists()


def test_standalone_installer_can_import_runtime_with_isolated_python():
    import subprocess
    import sys
    from genesis.tts import installer
    result = subprocess.run([sys.executable, '-I', '-B', '-c',
        'import runpy,sys; runpy.run_path(sys.argv[1]); from runtime import ready; assert callable(ready)',
        str(installer.HERE / 'installer.py')], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
