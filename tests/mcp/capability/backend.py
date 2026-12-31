"""Actual engines; only explicit test asset locations differ from an installation.

No readiness flag, calculation service, model, steps or job manager is replaced.
"""
import json
import os
from pathlib import Path
import runpy
import sys

sys.path.insert(0, sys.argv.pop(1))
selection = json.loads(Path(os.environ['GENESIS_CAPABILITY_PATHS']).read_text(encoding='utf-8'))
import genesis.video.providers as providers

# A source checkout has no packaged support location. Reuse the already verified
# local support/engine bytes instead of copying another complete installation.
providers.engine_root = lambda identity: Path(selection['h3_support'])
original_module = providers.VideoProviders._module
def located_module(self, value):
    module = original_module(self, value)
    if value['id'] == 'minimax-h3':
        identity = module._module('runtime_identity')
        engine = Path(selection['h3_engine'])
        profile = json.loads((Path(module.__file__).parent/'resources/newpy-profile.json').read_text(encoding='utf-8'))
        assert identity.sha256(engine/'h3-core-identity.json') == profile['core_identity_sha256']
        assert identity.sha256(engine/'workflow-engine.json') == profile['workflow_identity_sha256']
        identity.validate_core_identity(engine)
        module._workflow_engine = lambda: engine
    return module
providers.VideoProviders._module = located_module
runpy.run_module('genesis.runtime.server', run_name='__main__')
