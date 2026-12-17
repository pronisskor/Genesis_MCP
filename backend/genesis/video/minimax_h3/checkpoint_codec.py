"""Versioned CPU AV checkpoints. No pickle, models, CUDA calls, or import-time Torch."""
from __future__ import annotations
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import stat
from uuid import uuid4

VERSION = 1


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8')


def fingerprint(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def file_sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        while chunk := stream.read(8 * 1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def location(root, key):
    root = Path(root).absolute()
    if not re.fullmatch('[0-9a-f]{64}', str(key)) or root.resolve() != root:
        raise ValueError('Checkpoint location is not an owned plain directory/key')
    target = root / key
    if target.exists() and (target.resolve() != target or not target.is_dir()):
        raise ValueError('Checkpoint directory is redirected')
    return root, target


def _plain_file(path):
    attrs = path.lstat()
    if not path.is_file() or attrs.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError('Checkpoint payload is not a plain file')


def inspect_checkpoint(root, key, identity):
    _, target = location(root, key)
    if fingerprint(identity) != key:
        raise ValueError('Checkpoint input fingerprint differs')
    if not target.exists():
        return None
    try:
        manifest_path, payload = target / 'manifest.json', target / 'tensors.safetensors'
        _plain_file(manifest_path)
        _plain_file(payload)
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        if (manifest.get('version') != VERSION or manifest.get('complete') is not True
                or manifest.get('key') != key or manifest.get('identity') != identity
                or manifest.get('payload_bytes') != payload.stat().st_size
                or manifest.get('payload_sha256') != file_sha(payload)
                or manifest.get('tree_sha256') != fingerprint(manifest['tree'])):
            raise ValueError('Checkpoint is incomplete, corrupt, or belongs to other inputs')
        return manifest
    except (OSError, KeyError, TypeError, json.JSONDecodeError) as error:
        raise ValueError('Checkpoint is incomplete or unreadable') from error


def validate_av(value):
    import torch
    if not isinstance(value, dict) or set(value) != {'latent', 'conditioning', 'sigmas'}:
        raise ValueError('Checkpoint must contain AV, conditioning, and remaining sigmas')
    latent = value['latent']
    samples = latent.get('samples') if isinstance(latent, dict) else None
    parts = getattr(samples, 'tensors', None)
    if not getattr(samples, 'is_nested', False) or not isinstance(parts, (tuple, list)) or len(parts) != 2:
        raise ValueError('Both native video and audio tensors are required')
    video, audio = parts
    if (not isinstance(video, torch.Tensor) or video.ndim != 5 or video.shape[1] != 24
            or not isinstance(audio, torch.Tensor) or audio.ndim != 4 or tuple(audio.shape[1:3]) != (32, 2)
            or min(video.shape) <= 0 or min(audio.shape) <= 0 or video.shape[0] != audio.shape[0]):
        raise ValueError('Native H3 AV shapes are incompatible')
    if not isinstance(value['conditioning'], list) or not value['conditioning']:
        raise ValueError('Photo/text conditioning cannot be omitted')
    sigmas = value['sigmas']
    if (not isinstance(sigmas, torch.Tensor) or sigmas.ndim != 1 or sigmas.numel() != 2
            or not torch.isfinite(sigmas).all().item() or sigmas[0].item() <= 0 or sigmas[-1].item() != 0):
        raise ValueError('The checkpoint must preserve the final one-step sigma schedule')


def _pack(value, tensors):
    import torch
    if isinstance(value, torch.Tensor):
        if value.layout != torch.strided:
            raise TypeError('Only ordinary dense tensors can be checkpointed')
        name = 't' + str(len(tensors))
        tensors[name] = value.detach().to('cpu').contiguous().clone()
        return {'type': 'tensor', 'name': name}
    if getattr(value, 'is_nested', False) and type(value).__name__ == 'NestedTensor':
        return {'type': 'nested', 'items': [_pack(v, tensors) for v in value.tensors]}
    if isinstance(value, dict):
        if not all(isinstance(k, str) for k in value):
            raise TypeError('Conditioning dictionary keys must be strings')
        return {'type': 'dict', 'items': [[k, _pack(v, tensors)] for k, v in value.items()]}
    if isinstance(value, (list, tuple)):
        return {'type': 'tuple' if isinstance(value, tuple) else 'list', 'items': [_pack(v, tensors) for v in value]}
    if value is None or type(value) in (str, int, bool) or type(value) is float and math.isfinite(value):
        return {'type': 'value', 'value': value}
    raise TypeError('Unsupported checkpoint value: ' + type(value).__name__)


def _unpack(tree, tensors, nested_factory, depth=0):
    if depth > 64 or not isinstance(tree, dict):
        raise ValueError('Checkpoint typed tree is invalid')
    kind = tree.get('type')
    if kind == 'tensor':
        return tensors[tree['name']]
    if kind == 'value':
        value = tree['value']
        if value is None or type(value) in (str, int, bool) or type(value) is float and math.isfinite(value):
            return value
    if kind in ('list', 'tuple', 'nested'):
        values = [_unpack(t, tensors, nested_factory, depth + 1) for t in tree['items']]
        return tuple(values) if kind == 'tuple' else nested_factory(values) if kind == 'nested' else values
    if kind == 'dict':
        pairs = tree['items']
        if not all(isinstance(p, list) and len(p) == 2 and isinstance(p[0], str) for p in pairs):
            raise ValueError('Checkpoint dictionary tree differs')
        if len({p[0] for p in pairs}) != len(pairs):
            raise ValueError('Checkpoint has duplicate dictionary keys')
        return {k: _unpack(v, tensors, nested_factory, depth + 1) for k, v in pairs}
    raise ValueError('Unknown checkpoint type')


def save_checkpoint(root, key, identity, value, cancelled=lambda: False):
    from safetensors.torch import save_file
    root, target = location(root, key)
    if fingerprint(identity) != key:
        raise ValueError('Checkpoint input fingerprint differs')
    if cancelled():
        raise InterruptedError('Checkpoint cancelled')
    validate_av(value)
    existing = inspect_checkpoint(root, key, identity)
    if existing is not None:
        return existing
    tensors = {}
    tree = _pack(value, tensors)
    root.mkdir(parents=True, exist_ok=True)
    temporary = root / ('.stage-' + uuid4().hex)
    temporary.mkdir()
    try:
        path = temporary / 'tensors.safetensors'
        save_file(tensors, str(path), metadata={'format': 'genesis-h3-av-v1'})
        manifest = {'version': VERSION, 'key': key, 'identity': identity, 'complete': True,
                    'payload_bytes': path.stat().st_size, 'payload_sha256': file_sha(path),
                    'tree': tree, 'tree_sha256': fingerprint(tree),
                    'tensors': {k: {'dtype': str(v.dtype), 'shape': list(v.shape)} for k, v in tensors.items()}}
        if cancelled():
            raise InterruptedError('Checkpoint cancelled before publication')
        (temporary / 'manifest.json').write_bytes(canonical(manifest))
        try:
            temporary.rename(target)
        except FileExistsError:
            # A complete checkpoint from another owned writer wins; never replace it.
            return inspect_checkpoint(root, key, identity)
        return manifest
    finally:
        if temporary.exists():
            shutil.rmtree(temporary)


def load_checkpoint(root, key, identity, nested_factory):
    from safetensors.torch import load_file
    manifest = inspect_checkpoint(root, key, identity)
    if manifest is None:
        raise ValueError('No complete checkpoint exists for these inputs')
    tensors = load_file(str(location(root, key)[1] / 'tensors.safetensors'), device='cpu')
    expected = manifest['tensors']
    if set(tensors) != set(expected) or any(str(v.dtype) != expected[k]['dtype']
            or list(v.shape) != expected[k]['shape'] for k, v in tensors.items()):
        raise ValueError('Checkpoint tensor shape or dtype differs')
    value = _unpack(manifest['tree'], tensors, nested_factory)
    validate_av(value)
    return value
