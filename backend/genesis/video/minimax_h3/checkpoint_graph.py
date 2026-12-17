"""Pure graph preparation: decide reuse without importing Torch or starting models."""
from __future__ import annotations
import copy
import importlib.util
from pathlib import Path


def codec():
    spec = importlib.util.spec_from_file_location('h3_checkpoint_graph_codec', Path(__file__).with_name('checkpoint_codec.py'))
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


def ancestors(graph, roots):
    result = set()
    def visit(identifier):
        if identifier in result:
            return
        if identifier not in graph:
            raise ValueError('Checkpoint graph has a missing dependency')
        result.add(identifier)
        for value in graph[identifier]['inputs'].values():
            if isinstance(value, list) and len(value) == 2 and isinstance(value[0], str) and isinstance(value[1], int):
                visit(value[0])
    for identifier in roots:
        visit(identifier)
    return {k: copy.deepcopy(v) for k, v in graph.items() if k in result}


def owned_configuration(config):
    package = Path(config['package_root']).absolute()
    root = Path(config['checkpoint_root']).absolute()
    if package.resolve() != package or root.resolve() != root or not root.is_relative_to(package) or root == package:
        raise ValueError('Checkpoint root must be inside the owned trial folder')
    return root


def apply_checkpoint(graph, metadata, references, config):
    c = codec()
    root = owned_configuration(config)
    if metadata['steps'] not in ([n, 1] for n in range(3, 8)) or any(k not in graph for k in ('125', '195', '194', '196', '202', '203', '122')):
        raise ValueError('Checkpoint trial requires the selected native H3 first-pass + 1 graph')
    for model in config['models']:
        path = Path(model['path'])
        s = path.stat()
        if s.st_size != model['bytes'] or s.st_mtime_ns != model['mtime_ns']:
            raise ValueError('A prepared trial model changed; prepare a new checkpoint identity')
    identity = {'schema': 1, 'core_fingerprint': config['core_fingerprint'], 'models': config['models'],
                'stage_graph': ancestors(graph, ('125', '195', '194')),
                'reference_sha256': [c.file_sha(p) for p in references],
                'base': [metadata['stage1_width'], metadata['stage1_height']],
                'frame_count': metadata['frame_count'], 'fps': metadata['fps'], 'seed': metadata['seed']}
    key = c.fingerprint(identity)
    record = c.inspect_checkpoint(root, key, identity)
    result = copy.deepcopy(graph)
    identifier = '9401'
    if identifier in result:
        raise ValueError('Checkpoint node identity collides with the original graph')
    inputs = {'cache_key': key, 'identity_json': c.canonical(identity).decode('utf-8')}
    if record is None:
        inputs.update(latent=['125', 1], conditioning=['195', 0], sigmas=['194', 1])
    result[identifier] = {'class_type': 'GenesisH3LoadStage' if record else 'GenesisH3SaveStage', 'inputs': inputs}
    result['196']['inputs']['av_latent'] = [identifier, 0]
    result['202']['inputs']['conditioning'] = [identifier, 1]
    result['203']['inputs']['sigmas'] = [identifier, 2]
    result['122']['class_type'] = 'GenesisH3LowMemoryDecode'
    result['122']['inputs']['tile_size'] = 256
    result = ancestors(result, ('144', '205'))
    output = copy.deepcopy(metadata)
    output['executed_steps'] = [0, 1] if record else list(metadata['steps'])
    output['checkpoint'] = {'key': key, 'identity': identity, 'reused_stage1': bool(record),
                            'stage': 'resume' if record else 'save-after-first-pass',
                            'audio_and_reference_conditioning_preserved': True}
    output['vae_decode'] = {'tile_size': 256, 'tile_batch': 1, 'native_precision_preserved': True}
    output['graph_sha256'] = c.fingerprint(result)
    return result, output
