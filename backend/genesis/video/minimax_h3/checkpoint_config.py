"""Build portable checkpoint identities from the selected external installation."""
import hashlib
import importlib.util
import json
from pathlib import Path


def prepare(root, model_root, cache_root, metadata, run_dir):
    root, model_root, cache_root, run_dir = map(lambda p: Path(p).resolve(), (root, model_root, cache_root, run_dir))
    if cache_root.parent != run_dir.parent.parent.parent:
        raise ValueError('H3 checkpoint cache must stay in the owned job workspace')
    settings = json.loads((root / 'settings.json').read_text(encoding='utf8'))
    models = []
    for item in settings['models']:
        path = (model_root / item['path']).resolve(strict=True)
        if not path.is_relative_to(model_root):
            raise ValueError('H3 checkpoint model path escaped its configured root')
        stat = path.stat()
        if stat.st_size != item['bytes']:
            raise ValueError('H3 checkpoint model size changed')
        models.append({'path': str(path), 'bytes': stat.st_size, 'mtime_ns': stat.st_mtime_ns})
    perf_path = Path(__file__).with_name('performance.py')
    spec = importlib.util.spec_from_file_location('h3_checkpoint_selected_performance', perf_path)
    perf = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(perf)
    profile = perf.load_profile(root, first_pass_steps=metadata['steps'][0])
    for key in ('lora', 'vae'):
        if profile.get(key):
            asset = profile[key]
            path = Path(asset['path'])
            stat = path.stat()
            models.append({'path': str(path), 'bytes': stat.st_size, 'mtime_ns': stat.st_mtime_ns, 'sha256': asset['sha256']})
    digest = hashlib.sha256()
    for name in ('graph.py', 'service.py', 'performance.py', 'checkpoint_graph.py', 'checkpoint_codec.py'):
        digest.update(name.encode())
        digest.update(Path(__file__).with_name(name).read_bytes())
    for name in ('h3-core-identity.json', 'H3-FILES.sha256', 'runtime_identity.json'):
        path = root / name
        if path.is_file():
            digest.update(path.read_bytes())
    value = {'schema': 1, 'package_root': str(cache_root.parent), 'checkpoint_root': str(cache_root),
             'models': models, 'core_fingerprint': digest.hexdigest()}
    (run_dir / 'checkpoint_config.json').write_text(json.dumps(value, ensure_ascii=False), encoding='utf8')
    return value
