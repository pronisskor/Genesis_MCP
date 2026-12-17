"""Nodes for the isolated trial only; imports do not initialize GPU work."""
from __future__ import annotations
import importlib.util
import json
import os
from pathlib import Path
import sys
import types


def addon_root():
    return Path(__file__).resolve().parents[2]


def configuration():
    path = Path(os.environ.get('GENESIS_H3_CHECKPOINT_CONFIG', str(addon_root() / 'checkpoint_config.json')))
    return json.loads(path.read_text(encoding='utf-8'))


def codec():
    spec = importlib.util.spec_from_file_location('h3_checkpoint_node_codec', addon_root() / 'checkpoint_codec.py')
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


def interrupted():
    management = sys.modules.get('comfy.model_management')
    if management is not None:
        management.throw_exception_if_processing_interrupted()
    return False


def checkpoint_root():
    config = configuration()
    package, root = Path(config['package_root']).absolute(), Path(config['checkpoint_root']).absolute()
    if package.resolve() != package or root.resolve() != root or root == package or not root.is_relative_to(package):
        raise ValueError('Checkpoint path escaped the owned trial')
    return root


class GenesisH3SaveStage:
    @classmethod
    def INPUT_TYPES(cls):
        return {'required': {'latent': ('LATENT',), 'conditioning': ('CONDITIONING',), 'sigmas': ('SIGMAS',),
                             'cache_key': ('STRING',), 'identity_json': ('STRING',)}}
    RETURN_TYPES = ('LATENT', 'CONDITIONING', 'SIGMAS')
    FUNCTION = 'save'
    CATEGORY = 'Genesis/H3 trial'

    def save(self, latent, conditioning, sigmas, cache_key, identity_json):
        codec().save_checkpoint(checkpoint_root(), cache_key, json.loads(identity_json),
            {'latent': latent, 'conditioning': conditioning, 'sigmas': sigmas}, cancelled=interrupted)
        return latent, conditioning, sigmas


class GenesisH3LoadStage:
    @classmethod
    def INPUT_TYPES(cls):
        return {'required': {'cache_key': ('STRING',), 'identity_json': ('STRING',)}}
    RETURN_TYPES = ('LATENT', 'CONDITIONING', 'SIGMAS')
    FUNCTION = 'load'
    CATEGORY = 'Genesis/H3 trial'

    def load(self, cache_key, identity_json):
        interrupted()
        from comfy.nested_tensor import NestedTensor
        result = codec().load_checkpoint(checkpoint_root(), cache_key, json.loads(identity_json), NestedTensor)
        interrupted()
        return result['latent'], result['conditioning'], result['sigmas']


class GenesisH3LowMemoryDecode:
    @classmethod
    def INPUT_TYPES(cls):
        return {'required': {'samples': ('LATENT',), 'vae': ('VAE',),
                             'tile_size': ('INT', {'default': 256, 'min': 256, 'max': 256})}}
    RETURN_TYPES = ('IMAGE',)
    FUNCTION = 'decode'
    CATEGORY = 'Genesis/H3 trial'

    def decode(self, vae, samples, tile_size):
        native = getattr(vae, 'first_stage_model', None)
        if (tile_size != 256 or getattr(native, 'tile_size', None) != 256
                or getattr(native, 'tiling', None) is not True or getattr(native, 'tile_overlap_min', None) != 64
                or getattr(native, 'clip_length', None) != 17 or getattr(native, 'vae_ratio', None) != 16
                or not callable(getattr(native, '_decode_tile_row', None))):
            raise ValueError('Native H3 tile256/overlap64/clip17 contract differs')
        own = '_decode_tile_row' in native.__dict__
        previous = native.__dict__.get('_decode_tile_row')
        def one_tile(instance, z_row, x_idx, x_len):
            for start, length in zip(x_idx, x_len):
                interrupted()
                yield instance._decode_pixels(z_row[..., start // instance.vae_ratio:(start + length) // instance.vae_ratio])
        import nodes
        try:
            native._decode_tile_row = types.MethodType(one_tile, native)
            return nodes.VAEDecode().decode(vae, samples)
        finally:
            if own:
                native._decode_tile_row = previous
            else:
                del native._decode_tile_row


NODE_CLASS_MAPPINGS = {c.__name__: c for c in (GenesisH3SaveStage, GenesisH3LoadStage, GenesisH3LowMemoryDecode)}
