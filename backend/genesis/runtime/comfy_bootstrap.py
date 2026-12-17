"""Run H3 Comfy code with the pinned common interpreter and engine libraries.

The Windows embedded _pth ignores PYTHONPATH. These explicit paths apply only
to this owned child; the parent and its installed libraries stay unchanged.
"""
import importlib.metadata as metadata
import json
import os
from pathlib import Path
import runpy
import sys

def main():
    comfy,dependencies,receipt=map(lambda p:Path(p).resolve(),sys.argv[1:4])
    arguments=sys.argv[4:]
    manifest=json.loads((dependencies/'generation-runtime.json').read_text(encoding='utf-8'))
    if manifest.get('python_abi')!='cp'+str(sys.version_info.major)+str(sys.version_info.minor):
        raise RuntimeError('H3 libraries do not match the common Python ABI')
    if metadata.version('torch')!='2.10.0+cu130':
        raise RuntimeError('H3 libraries do not match the pinned common torch')
    entry=comfy/'main.py'
    if not entry.is_file():raise FileNotFoundError('H3 Comfy entry point is missing')
    from genesis_newpy_runtime import engine_packages
    packages=engine_packages(dependencies,'h3')
    if packages is None:raise RuntimeError('H3 engine libraries are missing')
    sys.path[:0]=[str(comfy),str(packages)]
    record={'python_version':'.'.join(map(str,sys.version_info[:3])),'executable':str(Path(sys.executable).resolve()),
        'dependency_root':str(dependencies),'comfy_root':str(comfy),'packages':{name:metadata.version(name) for name in ['torch','transformers','comfy-kitchen','av']}}
    record['sys_path'] = list(sys.path)
    receipt.write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding='utf-8')
    # Optional verification trace lives only in this operation's owned workspace.
    # Audit source execution as well as native extension loads before they occur.
    if os.environ.get('GENESIS_ENGINE_IMPORT_AUDIT') == '1':
        seen = set()
        trace = receipt.with_suffix('.imports.jsonl')
        def audit(event, args):
            filename = getattr(args[0], 'co_filename', None) if event == 'exec' else args[1] if event == 'import' and len(args) > 1 else None
            if not isinstance(filename, str) or filename.startswith('<') or filename in seen:
                return
            seen.add(filename)
            with trace.open('a', encoding='utf-8') as log:
                log.write(json.dumps({'event': event, 'path': filename}, ensure_ascii=False) + '\n')
        sys.addaudithook(audit)
    sys.argv=[str(entry),*arguments]
    runpy.run_path(str(entry),run_name='__main__')

if __name__=='__main__':main()
