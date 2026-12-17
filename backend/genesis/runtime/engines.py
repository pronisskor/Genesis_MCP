"""Resolve app-owned engine code without discovering an external installation."""
import os
from pathlib import Path
import sys


def packaged_engines_root():
    backend = Path(__file__).resolve().parents[2]
    if backend.parent.name.lower() != 'resources': return None
    from genesis.runtime.minigene_support import selected_root
    return (selected_root(backend.parent) or backend.parent) / 'engines'


def engines_root():
    packaged = packaged_engines_root()
    return packaged if packaged is not None else Path(__file__).resolve().parents[3] / 'engine_bundles'


def engine_root(identity):
    if identity != 'h3':
        raise ValueError('Unknown internal engine')
    return engines_root() / identity


def child_dependencies():
    root = Path(sys.executable).resolve().parent
    if not (root / 'generation-runtime.json').is_file():
        raise RuntimeError('MiniGene 공통 실행환경을 확인하세요.')
    return root


def common_ffmpeg():
    directory = Path(sys.executable).resolve().parent / 'Lib/site-packages/imageio_ffmpeg/binaries'
    candidates = sorted(directory.glob('ffmpeg*.exe'))
    if len(candidates) != 1:
        raise RuntimeError('MiniGene 공통 ffmpeg 실행 파일을 확인하세요.')
    return candidates[0].resolve()
