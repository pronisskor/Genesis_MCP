import sys,zipfile,hashlib,json
from pathlib import Path
source,target=map(Path,sys.argv[1:3]);files={}
with zipfile.ZipFile(target,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=3) as z:
 for file in sorted(source.rglob('*')):
  if not file.is_file():continue
  assert not file.is_symlink()
  relative=file.relative_to(source).as_posix();info=zipfile.ZipInfo(relative,(2026,12,16,0,0,0));info.compress_type=zipfile.ZIP_DEFLATED
  with file.open('rb') as inp,z.open(info,'w',force_zip64=True) as out:
   import shutil
   shutil.copyfileobj(inp,out,1024*1024)
  with file.open('rb') as inp:digest=hashlib.file_digest(inp,'sha256').hexdigest()
  files[relative]={'bytes':file.stat().st_size,'sha256':digest}
 info=zipfile.ZipInfo('COMPONENT.json',(2026,12,16,0,0,0));info.compress_type=zipfile.ZIP_DEFLATED
 z.writestr(info,json.dumps({'schema':1,'files':files},indent=2))
with target.open('rb') as inp:digest=hashlib.file_digest(inp,'sha256').hexdigest()
print(json.dumps({'bytes':target.stat().st_size,'sha256':digest,'files':len(files)+1,'expanded_bytes':sum(r['bytes'] for r in files.values())+1048576}))
