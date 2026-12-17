"""Collect notices from the exact newly installed distributions, without imports."""
import hashlib,importlib.metadata as metadata,json,shutil,sys
from pathlib import Path
root=Path(__file__).resolve().parents[3];work=json.loads((root/'docs/mcp/feature-links/working.json').read_text(encoding='utf-8'));runtime=Path(work['runtime'])
assert Path(sys.executable).resolve()==(runtime/'python.exe').resolve()
rows=json.loads((root/'docs/mcp/feature-links/cut-dependencies.json').read_text(encoding='utf-8'))['added'];record=[]
for row in rows:
    dist=metadata.distribution(row['name']);assert dist.version==row['version']
    copied=[]
    for relative in dist.files or []:
        source=Path(dist.locate_file(relative)).resolve()
        if not source.is_file() or not source.is_relative_to(runtime):continue
        if not (any(part.lower()=='licenses' for part in relative.parts) or source.name.lower().startswith(('license','notice','copying','authors'))):continue
        target=root/'notices/mcp-feature-links/cut-packages'/(row['name']+'-'+row['version'])/Path(relative)
        assert target.resolve().is_relative_to((root/'notices/mcp-feature-links').resolve())
        target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(source,target)
        with target.open('rb') as stream:digest=hashlib.file_digest(stream,'sha256').hexdigest()
        copied.append({'file':target.relative_to(root).as_posix(),'sha256':digest})
    record.append({'name':row['name'],'version':row['version'],'url':row['url'],'archive_sha256':row['sha256'],'license':row['license'],'notices':copied})
(root/'docs/mcp/feature-links/package-notices.json').write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding='utf-8')
print('EXACT_PACKAGE_NOTICES_RECORDED',len(record),flush=True)
