import copy
import importlib.util
from pathlib import Path

import pytest


def updater():
    file = Path(__file__).resolve().parents[2] / 'scripts/newpy/updater.py'
    spec = importlib.util.spec_from_file_location('newpy_updater_test', file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def descriptor(module):
    return {'schemaVersion': 1, 'repository': 'pronisskor/Genesis_newPY', 'track': 'minimax-h3-16gb',
            'version': '0.2.0', 'buildId': '20261209.120000000000', 'runtime': module.RUNTIME,
            'manifestSha256': '1' * 64, 'package': {'name': 'Genesis-minimax-h3-16gb-0.2.0-20261209.120000000000.zip',
                                                  'size': 100, 'sha256': '2' * 64}}


def test_newpy_updater_accepts_only_its_own_repository_and_track():
    module = updater()
    value = descriptor(module)
    assert module.validate_descriptor(value)['repository'] == 'pronisskor/Genesis_newPY'
    for repository in ('pronisskor/MiniGene', 'pronisskor/Genesis', 'someone/Genesis_newPY'):
        other = copy.deepcopy(value)
        other['repository'] = repository
        with pytest.raises(module.UpdateError):
            module.validate_descriptor(other)
    other = copy.deepcopy(value)
    other['track'] = 'minimax'
    with pytest.raises(module.UpdateError):
        module.validate_descriptor(other)


def test_download_links_cannot_cross_into_the_original_minigene_repository():
    module = updater()
    assert module.asset_url({'id': 123, 'url': module.API + '/releases/assets/123'}).startswith(module.API)
    with pytest.raises(module.UpdateError):
        module.asset_url({'id': 123, 'url': 'https://api.github.com/repos/pronisskor/MiniGene/releases/assets/123'})


def test_identity_accepts_only_newpy_application(tmp_path, monkeypatch):
    module = updater()
    (tmp_path / 'resources').mkdir()
    (tmp_path / 'resources/app.asar').touch()
    (tmp_path / 'version').write_text(module.RUNTIME['electron'])
    package = {'name': 'genesis-newpy', 'version': '0.2.0'}
    monkeypatch.setattr(module, 'read_asar_json', lambda file, name: package if name == 'package.json' else
                        {'releaseTrack': 'minimax-h3-16gb', 'buildId': '20261209.104047000000'})
    assert module.identity(tmp_path)['version'] == '0.2.0'
    package['name'] = 'genesis'
    with pytest.raises(module.UpdateError):
        module.identity(tmp_path)
