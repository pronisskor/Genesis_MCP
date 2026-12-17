from pathlib import Path
import json
from unittest.mock import Mock

from genesis.tts.runtime import MODEL_FILES, RuntimeInstaller, ready, runtime_directory


def test_default_location_follows_installation_not_username(tmp_path, monkeypatch):
    monkeypatch.delenv('GENESIS_TTS_ROOT', raising=False)
    module = tmp_path/"다른 설치 폴더's"/'app/resources/backend/genesis/tts/runtime.py'
    assert runtime_directory(module) == module.parents[5]/'tts-runtime'
    config = module.parents[3]/'voxcpm2-runtime.json'
    config.parent.mkdir(parents=True)
    config.write_text(json.dumps({'root':'../../my-speech'}))
    assert runtime_directory(module).resolve() == module.parents[5]/'my-speech'
    monkeypatch.setenv('GENESIS_TTS_ROOT', str(tmp_path/'override'))
    assert runtime_directory(module) == tmp_path/'override'


def test_health_requires_tokenizer_and_config_not_only_two_weights(tmp_path):
    python = tmp_path/'.venv/Scripts/python.exe'
    python.parent.mkdir(parents=True);python.touch()
    model = tmp_path/'model';model.mkdir()
    for name in MODEL_FILES[:-1]:(model/name).touch()
    assert not ready(tmp_path)
    (model/MODEL_FILES[-1]).touch()
    assert ready(tmp_path)


def test_interrupted_install_is_retryable_and_does_not_report_active(tmp_path):
    (tmp_path/'install-status.json').write_text(json.dumps({'state':'installing','phase':'model','error':None}))
    installer=RuntimeInstaller(tmp_path)
    assert installer.status()['state']=='failed'
    assert installer.status()['active'] is False


def test_double_click_does_not_start_two_installers(tmp_path, monkeypatch):
    process=Mock();process.poll.return_value=None
    spawn=Mock(return_value=process)
    monkeypatch.setattr('genesis.tts.runtime.subprocess.Popen',spawn)
    installer=RuntimeInstaller(tmp_path)
    assert installer.start()['active']
    assert installer.start()['active']
    assert spawn.call_count==1
    args=spawn.call_args.args[0]
    assert args[-1]==str(tmp_path)
    assert spawn.call_args.kwargs['env']['PYTHONUTF8']=='1'


def test_installer_downloads_even_when_packaged_app_is_offline(tmp_path, monkeypatch):
    from genesis.tts.installer import installer_environment
    for name in ('HF_HUB_OFFLINE','TRANSFORMERS_OFFLINE','PYTHONHOME','PYTHONPATH','VIRTUAL_ENV'):
        monkeypatch.setenv(name,'1')
    environment=installer_environment(tmp_path)
    assert 'HF_HUB_OFFLINE' not in environment
    assert 'TRANSFORMERS_OFFLINE' not in environment
    assert 'PYTHONPATH' not in environment
    assert environment['UV_PYTHON_INSTALL_DIR']==str(tmp_path/'python')
    assert environment['HF_HOME']==str(tmp_path/'cache/huggingface')
    assert environment['UV_PYTHON_NO_REGISTRY']=='1'


def test_moved_environment_is_not_ready_until_venv_is_repaired(tmp_path):
    from genesis.tts.runtime import venv_usable
    python=tmp_path/'.venv/Scripts/python.exe';python.parent.mkdir(parents=True);python.touch()
    cfg=tmp_path/'.venv/pyvenv.cfg'
    cfg.write_text('home = '+str(tmp_path/'previous-location/python'))
    assert not venv_usable(tmp_path)
    home=tmp_path/'python';home.mkdir()
    cfg.write_text('home = '+str(home))
    assert venv_usable(tmp_path)
