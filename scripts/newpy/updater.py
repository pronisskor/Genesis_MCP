"""Genesis portable program updater, stdlib only. Never logs credentials or URLs.

Path, ASAR, process and atomic-copy primitives adapted from Genesis's
scripts/base-incremental-update/incremental_update.py; source notices preserved.
The journal is durable before the first replacement. Runtime files are read-only.
"""
import argparse
import base64
from contextlib import contextmanager
import ctypes
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import struct
import subprocess
import sys
import threading
import time
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError, URLError
from uuid import uuid4
import zipfile

REPOSITORY='pronisskor/Genesis_newPY'
API='https://api.github.com/repos/'+REPOSITORY
RUNTIME={'electron':'41.0.2','platform':'win32','arch':'x64','pythonAbi':'cp313'}
TRACKS={'minimax-h3-16gb'}
MAX_ARCHIVE=220*1024*1024
MAX_UNPACKED=450*1024*1024
MAX_FILE=280*1024*1024
MAX_JSON=2*1024*1024
MAX_FILES=2000
CDN_HOSTS={'release-assets.githubusercontent.com','objects.githubusercontent.com','github-releases.githubusercontent.com'}
HASH=re.compile(r'[0-9a-f]{64}\Z')
H3_ENGINE_PATCH_FILES=frozenset('h3-workflow-engine/'+name for name in (
    'build/ComfyUI/comfy/sd.py',
    'build/ComfyUI/comfy/ldm/minimax/vae.py',
    'H3-FILES.sha256', 'h3-core-identity.json', 'manifest.json',
    'WORKFLOW-FILES.sha256', 'workflow-engine.json',
))
H3_ENGINE_PIN='resources/backend/genesis/video/minimax_h3/workflow-engine-pin.json'
H3_PATCH_CONFIG='resources/backend/genesis/video/minimax_h3/resources/h3-engine-patch.json'
H3_PATCH_DATA='resources/backend/genesis/video/minimax_h3/resources/h3-engine-patch.txt'
H3_WORKFLOW_IDENTITY='h3-workflow-engine/workflow-engine.json'


class UpdateError(RuntimeError):pass
class BusyError(UpdateError):pass
class LockBusyError(BusyError):pass
class BackendBusyError(BusyError):pass


_backend_lease_local=threading.local()


@contextmanager
def backend_mutation_lease(target):
    """Exclusive with the packed backend lifetime; OS release survives crashes.

    Global Windows names do not depend on process profiles or cache paths.
    WaitForSingleObject/ReleaseMutex counts make same-thread nesting safe.
    """
    root=no_links(Path(target).absolute()).resolve()
    key=hashlib.sha256(str(root).lower().encode('utf-8')).hexdigest()
    if os.name!='nt':
        import fcntl
        held=getattr(_backend_lease_local,'held',set())
        if key in held:
            yield
            return
        file=no_links(Path('/tmp')/f'genesis-backend-lease-{os.getuid()}-{key}.lock')
        descriptor=os.open(file,os.O_RDWR|os.O_CREAT|getattr(os,'O_NOFOLLOW',0),0o600)
        with os.fdopen(descriptor,'a+b') as stream:
            if os.fstat(stream.fileno()).st_nlink!=1:raise UpdateError('Linked installation lease file')
            try:fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:raise BackendBusyError('Installation backend or mutation is active') from None
            _backend_lease_local.held=held|{key}
            try:yield
            finally:
                _backend_lease_local.held=held
                fcntl.flock(stream,fcntl.LOCK_UN)
        return
    from ctypes import wintypes
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.CreateMutexW.argtypes=(ctypes.c_void_p,wintypes.BOOL,wintypes.LPCWSTR);kernel.CreateMutexW.restype=wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes=(wintypes.HANDLE,wintypes.DWORD);kernel.WaitForSingleObject.restype=wintypes.DWORD
    kernel.ReleaseMutex.argtypes=kernel.CloseHandle.argtypes=(wintypes.HANDLE,)
    kernel.ReleaseMutex.restype=kernel.CloseHandle.restype=wintypes.BOOL
    handle=kernel.CreateMutexW(None,False,'Global\\GenesisBackendLease-'+key)
    if not handle:raise ctypes.WinError(ctypes.get_last_error())
    acquired=False
    try:
        status=kernel.WaitForSingleObject(handle,0)
        if status==0x102:raise BackendBusyError('Installation backend or mutation is active')
        if status not in (0,0x80):raise ctypes.WinError(ctypes.get_last_error())
        acquired=True
        yield
    finally:
        try:
            if acquired and not kernel.ReleaseMutex(handle):raise ctypes.WinError(ctypes.get_last_error())
        finally:
            if not kernel.CloseHandle(handle):raise ctypes.WinError(ctypes.get_last_error())


def release_track(value):
    if not isinstance(value,str) or value not in TRACKS:raise UpdateError('Unsupported release track')
    return value


def digest(file):
    with Path(file).open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()


def parse_json(raw):
    def pairs(items):
        result={}
        for key,value in items:
            if key in result:raise UpdateError('Duplicate JSON key')
            result[key]=value
        return result
    try:return json.loads(raw,object_pairs_hook=pairs)
    except (ValueError,UnicodeError,TypeError):raise UpdateError('Invalid JSON') from None


def load_json(file):
    if Path(file).stat().st_size>MAX_JSON:raise UpdateError('Metadata too large')
    return parse_json(Path(file).read_bytes())


def safe_name(name):
    if not isinstance(name,str) or not name or len(name)>220 or re.search(r'[\\:\x00-\x1f\x7f<>"|?*~]',name):
        raise UpdateError('Invalid update path')
    relative=PurePosixPath(name)
    if relative.is_absolute() or relative.as_posix()!=name:raise UpdateError('Invalid update path')
    for part in name.split('/'):
        if part in {'','.','..'} or part.endswith(('.',' ')) or re.fullmatch(r'(?i)(con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])(?:\..*)?',part):
            raise UpdateError('Invalid Windows path')
    return name


def reparse(file):
    try:
        info=file.lstat()
        return stat.S_ISLNK(info.st_mode) or bool(getattr(info,'st_file_attributes',0)&0x400)
    except FileNotFoundError:return False


def no_links(file):
    # Inspect ALL ancestors, including ancestors above the installation/cache root.
    for part in [file,*file.parents]:
        if reparse(part):raise UpdateError('Linked/reparse paths are not supported')
    return file


def secure_path(root,name):
    safe_name(name)
    root=no_links(Path(root).absolute())
    candidate=no_links(root.joinpath(*PurePosixPath(name).parts))
    if not candidate.resolve().is_relative_to(root.resolve()):raise UpdateError('Path leaves root')
    return candidate


def allowed_payload(name):
    if name == 'resources/backend/genesis/runtime/resources/minigene-h3-support.zip': return True
    if name in H3_ENGINE_PATCH_FILES or name==H3_ENGINE_PIN:return True
    if name in {'Genesis.exe','resources/app.asar','resources/updater/updater.py','resources/update-release.json'}:return True
    if not name.startswith(('resources/backend/genesis/','resources/backend/ltx_py_engine/')):return False
    parts=PurePosixPath(name).parts
    if any(p.casefold() in {'data','models','projects','results','queues','memory','auth','accounts','cache','logs','__pycache__','minimax','h3'} for p in parts):return False
    if Path(name).name.casefold() in {'startup.json','installation.json','auth.json','accounts.json','settings.json','credentials.json','token.json','secrets.json'}:return False
    # Python program source and immutable bundled resource config/tokenizer only.
    return Path(name).suffix=='.py' or '/resources/' in name.removeprefix('resources/') and Path(name).suffix in {'.json','.txt','.md'}


def write_json(file,value):
    file=no_links(Path(file).absolute());file.parent.mkdir(parents=True,exist_ok=True)
    temporary=file.with_name('.'+file.name+'-'+uuid4().hex+'.tmp')
    try:
        with temporary.open('x',encoding='utf-8') as stream:
            json.dump(value,stream,ensure_ascii=False,indent=2);stream.flush();os.fsync(stream.fileno())
        os.replace(temporary,file)
    finally:temporary.unlink(missing_ok=True)


def copy_atomic(source,destination,replace=os.replace):
    destination=no_links(Path(destination).absolute());destination.parent.mkdir(parents=True,exist_ok=True)
    temporary=destination.with_name('.'+destination.name+'-genesis-update-'+uuid4().hex+'.tmp')
    try:
        with temporary.open('xb') as out,Path(source).open('rb') as src:
            shutil.copyfileobj(src,out,1024*1024);out.flush();os.fsync(out.fileno())
        def target_state():
            no_links(destination)
            try:
                value=destination.stat();return (value.st_ino,value.st_size,value.st_mtime_ns)
            except FileNotFoundError:return None
        before=target_state();deadline=time.monotonic()+2
        while True:
            if target_state()!=before:raise UpdateError('Target changed while Windows file access was blocked')
            try:replace(temporary,destination);break
            except PermissionError as error:
                if os.name!='nt' or getattr(error,'winerror',None) not in {5,32,33} or time.monotonic()>=deadline:raise
                if target_state()!=before:raise UpdateError('Target changed while Windows file access was blocked') from None
                time.sleep(.1)
    finally:temporary.unlink(missing_ok=True)


def read_asar_json(file,name):
    try:
        with Path(file).open('rb') as stream:
            _,size=struct.unpack('<II',stream.read(8))
            if not 8<=size<=8_000_000:raise ValueError()
            header=stream.read(size);length=struct.unpack('<I',header[4:8])[0]
            if length>size-8:raise ValueError()
            node=parse_json(header[8:8+length])
            for part in name.split('/'):node=node['files'][part]
            offset=8+size+int(node['offset']);count=int(node['size'])
            if count<0 or count>MAX_JSON or offset<8+size or offset+count>file.stat().st_size:raise ValueError()
            stream.seek(offset);return parse_json(stream.read(count))
    except (OSError,ValueError,KeyError,TypeError,struct.error):raise UpdateError('Unrecognized Genesis archive') from None


def identity(target):
    target=no_links(Path(target).absolute())
    if target==Path(target.anchor) or not target.is_dir():raise UpdateError('Invalid installation root')
    package=read_asar_json(secure_path(target,'resources/app.asar'),'package.json')
    build=read_asar_json(target/'resources/app.asar','dist/build-info.json')
    if package.get('name')!='genesis-newpy':raise UpdateError('Unsupported Genesis_newPY application')
    track=release_track(build.get('releaseTrack'))
    if secure_path(target,'version').read_text().strip()!=RUNTIME['electron']:raise UpdateError('Unsupported Electron runtime')
    if not re.fullmatch(r'\d+\.\d+\.\d+',package.get('version','')):
        raise UpdateError('Unsupported application version')
    return {'version':package['version'],'buildId':build.get('buildId',''),'track':track}


def newer(version,build,current_version,current_build):
    def version_tuple(s):
        if not re.fullmatch(r'\d+\.\d+\.\d+',s):raise UpdateError('Invalid version')
        return tuple(map(int,s.split('.')))
    def build_tuple(s):
        if not re.fullmatch(r'\d{8}\.\d{1,14}',s):raise UpdateError('Invalid build ID')
        return tuple(map(int,s.split('.')))
    return (version_tuple(version),build_tuple(build))>(version_tuple(current_version),build_tuple(current_build))


def validate_descriptor(d,expected_track=None):
    if not isinstance(d,dict):raise UpdateError('Incompatible release')
    track=release_track(d.get('track'))
    if expected_track is not None and track!=release_track(expected_track):raise UpdateError('Release track mismatch')
    if d.get('schemaVersion')!=1 or d.get('repository')!=REPOSITORY or d.get('runtime')!=RUNTIME:
        raise UpdateError('Incompatible release')
    newer(d.get('version',''),d.get('buildId',''),'0.0.0','20000101.0')
    package=d.get('package',{})
    expected='Genesis-'+track+'-'+d['version']+'-'+d['buildId']+'.zip'
    if package.get('name')!=expected or not HASH.fullmatch(str(package.get('sha256',''))) or not HASH.fullmatch(str(d.get('manifestSha256',''))):
        raise UpdateError('Invalid release digest/name')
    if type(package.get('size'))!=int or not 1<=package['size']<=MAX_ARCHIVE:raise UpdateError('Invalid archive size')
    return d


def validate_manifest(m,d):
    track=release_track(d.get('track'))
    for key in ['schemaVersion','repository','track','version','buildId','runtime']:
        if m.get(key)!=d[key]:raise UpdateError('Manifest release mismatch')
    req=m.get('requires',{})
    if req.get('electron')!=RUNTIME['electron'] or not isinstance(req.get('versions'),list) or not req['versions']:
        raise UpdateError('Missing compatibility requirements')
    if any(not re.fullmatch(r'\d+\.\d+\.\d+',str(v)) for v in req['versions']):raise UpdateError('Invalid compatibility version')
    files=m.get('files')
    if not isinstance(files,dict) or not 1<=len(files)<=MAX_FILES:raise UpdateError('Invalid file list')
    engine=H3_ENGINE_PATCH_FILES.intersection(files)
    if engine and engine!=H3_ENGINE_PATCH_FILES:raise UpdateError('Incomplete H3 engine patch')
    folded=set();total=0
    for name,row in files.items():
        safe_name(name)
        key=name.casefold().upper()
        if key in folded or not allowed_payload(name):raise UpdateError('Protected/duplicate payload')
        folded.add(key)
        if not isinstance(row,dict) or not HASH.fullmatch(str(row.get('sha256',''))) or type(row.get('size'))!=int or not 0<=row['size']<=MAX_FILE:
            raise UpdateError('Invalid file hash/size')
        total+=row['size']
        if not isinstance(row.get('before'),list) or not row['before'] or any(x is not None and not HASH.fullmatch(str(x)) for x in row['before']):
            raise UpdateError('Invalid baseline hash')
        if name in engine and (len(row['before'])!=1 or row['before'][0] is None):
            raise UpdateError('H3 engine patch requires one existing file hash')
    if total>MAX_UNPACKED:raise UpdateError('Expanded update too large')
    if 'baselines' in m:
        seen=set()
        if not isinstance(m['baselines'],list) or not 1<=len(m['baselines'])<=64:raise UpdateError('Invalid baseline chain')
        for baseline in m['baselines']:
            # Published base v1 manifests predate the explicit baseline track.
            if baseline.get('track','base')!=track:raise UpdateError('Baseline track mismatch')
            identity_pair=(baseline.get('version'),baseline.get('buildId'))
            if identity_pair in seen or identity_pair[0] not in req['versions'] or identity_pair[1] not in req.get('buildIds',[]):raise UpdateError('Invalid baseline identity')
            seen.add(identity_pair)
            if set(baseline.get('files',{}))!=set(files):raise UpdateError('Incomplete baseline inventory')
            for name,value in baseline['files'].items():
                if value not in files[name]['before']:raise UpdateError('Baseline preimage mismatch')
    identities=m.get('identityFiles')
    if not isinstance(identities,dict) or any(name not in {'version','resources/default_app.asar','resources/runtime/python.exe','resources/runtime/python313.dll','resources/runtime/python313.zip'} or not HASH.fullmatch(str(value)) for name,value in identities.items()):
        raise UpdateError('Invalid runtime identity')
    return m


def unpack_verified(archive,d,destination):
    validate_descriptor(d);archive=no_links(Path(archive).absolute());destination=no_links(Path(destination).absolute())
    if archive.stat().st_size!=d['package']['size'] or digest(archive)!=d['package']['sha256']:raise UpdateError('Archive digest mismatch')
    if destination.exists():raise UpdateError('Extraction destination already exists')
    with zipfile.ZipFile(archive) as z:
        entries=z.infolist()
        if len(entries)>MAX_FILES+1:raise UpdateError('Too many archive files')
        names=set();folded=set();total=0
        for row in entries:
            safe_name(row.filename)
            key=row.filename.casefold().upper()
            if key in folded or row.is_dir() or row.flag_bits&1 or stat.S_IFMT(row.external_attr>>16) not in {0,stat.S_IFREG} or row.external_attr&0x400:
                raise UpdateError('Duplicate/link/encrypted archive entry')
            folded.add(key);names.add(row.filename);total+=row.file_size
            if row.file_size>MAX_FILE or total>MAX_UNPACKED or row.compress_type not in {zipfile.ZIP_STORED,zipfile.ZIP_DEFLATED}:
                raise UpdateError('Archive bounds exceeded')
        if 'UPDATE_MANIFEST.json' not in names or z.getinfo('UPDATE_MANIFEST.json').file_size>MAX_JSON:raise UpdateError('Missing manifest')
        raw=z.read('UPDATE_MANIFEST.json')
        if hashlib.sha256(raw).hexdigest()!=d['manifestSha256']:raise UpdateError('Manifest digest mismatch')
        m=validate_manifest(parse_json(raw),d)
        if names!={'UPDATE_MANIFEST.json',*('payload/'+name for name in m['files'])}:raise UpdateError('Unexpected archive paths')
        destination.mkdir(parents=True)
        for name,row in m['files'].items():
            info=z.getinfo('payload/'+name)
            if info.file_size!=row['size']:raise UpdateError('Archive file size mismatch')
            output=secure_path(destination/'payload',name);output.parent.mkdir(parents=True,exist_ok=True)
            count=0;sha=hashlib.sha256()
            with z.open(info) as source,output.open('xb') as out:
                while chunk:=source.read(1024*1024):
                    count+=len(chunk)
                    if count>row['size']:raise UpdateError('Decompression bound exceeded')
                    sha.update(chunk);out.write(chunk)
            if count!=row['size'] or sha.hexdigest()!=row['sha256']:raise UpdateError('Payload hash mismatch')
        write_json(destination/'manifest.json',m)
        return m


def windows_processes():
    if os.name!='nt':return []
    from ctypes import wintypes
    psapi=ctypes.WinDLL('psapi',use_last_error=True);kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.OpenProcess.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.DWORD];kernel.OpenProcess.restype=wintypes.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes=[wintypes.HANDLE,wintypes.DWORD,wintypes.LPWSTR,ctypes.POINTER(wintypes.DWORD)]
    kernel.GetExitCodeProcess.argtypes=[wintypes.HANDLE,ctypes.POINTER(wintypes.DWORD)]
    kernel.CloseHandle.argtypes=[wintypes.HANDLE]
    values=(wintypes.DWORD*32768)();used=wintypes.DWORD()
    if not psapi.EnumProcesses(values,ctypes.sizeof(values),ctypes.byref(used)):raise UpdateError('Cannot inspect running apps')
    result=[]
    for pid in values[:used.value//ctypes.sizeof(wintypes.DWORD)]:
        if pid in {0,os.getpid()}:continue
        handle=kernel.OpenProcess(0x1000,False,pid)
        if not handle:continue
        try:
            exit_code=wintypes.DWORD()
            if not kernel.GetExitCodeProcess(handle,ctypes.byref(exit_code)) or exit_code.value!=259:continue
            text=ctypes.create_unicode_buffer(32768);size=wintypes.DWORD(len(text))
            if kernel.QueryFullProcessImageNameW(handle,0,text,ctypes.byref(size)):result.append({'pid':pid,'path':text.value})
        finally:kernel.CloseHandle(handle)
    parents=windows_process_parents()
    for row in result:row['parentPid']=parents.get(row['pid'])
    return result


def windows_process_parents():
    from ctypes import wintypes
    class Entry(ctypes.Structure):
        _fields_=[('size',wintypes.DWORD),('usage',wintypes.DWORD),('pid',wintypes.DWORD),('heap',ctypes.c_void_p),
            ('module',wintypes.DWORD),('threads',wintypes.DWORD),('parent',wintypes.DWORD),('priority',wintypes.LONG),
            ('flags',wintypes.DWORD),('name',wintypes.WCHAR*260)]
    k=ctypes.WinDLL('kernel32',use_last_error=True);k.CreateToolhelp32Snapshot.argtypes=[wintypes.DWORD,wintypes.DWORD];k.CreateToolhelp32Snapshot.restype=wintypes.HANDLE
    k.Process32FirstW.argtypes=[wintypes.HANDLE,ctypes.POINTER(Entry)];k.Process32NextW.argtypes=k.Process32FirstW.argtypes;k.CloseHandle.argtypes=[wintypes.HANDLE]
    handle=k.CreateToolhelp32Snapshot(2,0)
    if handle==wintypes.HANDLE(-1).value:raise UpdateError('Cannot inspect bootstrap descendants')
    try:
        entry=Entry();entry.size=ctypes.sizeof(entry);parents={};ok=k.Process32FirstW(handle,ctypes.byref(entry))
        while ok:
            parents[entry.pid]=entry.parent;ok=k.Process32NextW(handle,ctypes.byref(entry))
        return parents
    finally:k.CloseHandle(handle)


def check_processes(target,processes=None,ignore_pid=None,ignore_descendants=False):
    target=Path(target).absolute()
    processes=windows_processes() if processes is None else processes
    ignored={os.getpid(),ignore_pid}
    if ignore_descendants and ignore_pid:
        while True:
            descendants={row['pid'] for row in processes if row.get('parentPid') in ignored}
            expanded=ignored|descendants
            if expanded==ignored:break
            ignored=expanded
    for row in processes:
        if row['pid'] in ignored:continue
        if Path(row['path']).absolute().is_relative_to(target):
            error=BusyError('Installation is busy');error.pid=row['pid'];error.file=Path(row['path']).relative_to(target).as_posix();raise error


def wait_until_idle(target,ignore_pid=None,timeout=5):
    deadline=time.monotonic()+timeout
    while True:
        try:check_processes(target,ignore_pid=ignore_pid);return
        except BusyError:
            if time.monotonic()>=deadline:raise
            time.sleep(.1)


@contextmanager
def installation_lock(cache):
    cache=no_links(Path(cache).absolute());cache.mkdir(parents=True,exist_ok=True)
    with secure_path(cache,'update.lock').open('a+b') as stream:
        if stream.tell()==0:stream.write(b'0');stream.flush()
        stream.seek(0)
        try:
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:raise LockBusyError('Another updater is active') from None
        try:yield
        finally:
            stream.seek(0)
            if os.name=='nt':msvcrt.locking(stream.fileno(),msvcrt.LK_UNLCK,1)
            else:fcntl.flock(stream,fcntl.LOCK_UN)


def installed_payload(target,name):
    if name in H3_ENGINE_PATCH_FILES:
        target=no_links(Path(target).absolute())
        if target.name.casefold()!='app':raise UpdateError('Unexpected H3 application directory')
        return secure_path(target.parent,name)
    return secure_path(target,name)


def check_baseline(target,m,*,check_identity=True):
    selected=None
    if check_identity:
        current=identity(target)
        if current['track']!=m['track']:raise UpdateError('Installation/release track mismatch')
        if current['version'] not in m['requires']['versions'] or not newer(m['version'],m['buildId'],current['version'],current['buildId']):
            raise UpdateError('Incompatible baseline version/build')
        if 'buildIds' in m['requires'] and current['buildId'] not in m['requires']['buildIds']:raise UpdateError('Incompatible baseline build')
        if 'baselines' in m:
            matches=[row for row in m['baselines'] if (row.get('version'),row.get('buildId'))==(current['version'],current['buildId'])]
            if len(matches)!=1:raise UpdateError('Unsupported baseline inventory')
            selected=matches[0]['files']
        for name,sha in m['identityFiles'].items():
            if digest(secure_path(target,name))!=sha:raise UpdateError('Runtime compatibility mismatch')
    rows=[]
    for name,row in m['files'].items():
        file=installed_payload(target,name)
        if file.exists() and not file.is_file():raise UpdateError('Non-file target')
        before=digest(file) if file.exists() else None
        if before not in row['before'] or selected is not None and before!=selected.get(name):raise UpdateError('Unknown modified baseline')
        rows.append({'name':name,'before':before,'after':row['sha256']})
    return rows


def rollback(target,transaction_root):
    with backend_mutation_lease(target):return _rollback(target,transaction_root)


def _rollback(target,transaction_root):
    target=no_links(Path(target).absolute());tx=no_links(Path(transaction_root).absolute())
    journal=load_json(secure_path(tx,'journal.json'))
    m=load_json(secure_path(tx,'manifest.json'))
    # Journal paths/hashes are always bound to the saved, validated file manifest.
    d={key:m[key] for key in ['schemaVersion','repository','track','version','buildId','runtime']}
    validate_manifest(m,d)
    if journal.get('track','base')!=m['track']:raise UpdateError('Rollback journal track mismatch')
    if journal.get('target')!=str(target) or not isinstance(journal.get('files'),list) or len(journal['files'])!=len(m['files']):raise UpdateError('Invalid rollback journal')
    seen=set()
    for row in journal['files']:
        name=row.get('name');safe_name(name)
        if name in seen or name not in m['files'] or row.get('before') not in m['files'][name]['before'] or row.get('after')!=m['files'][name]['sha256']:raise UpdateError('Invalid rollback scope')
        seen.add(name);file=installed_payload(target,name)
        actual=digest(file) if file.is_file() else None
        if actual not in {row['before'],row['after']}:raise UpdateError('Modified target prevents rollback')
        if row['before'] is not None and digest(secure_path(tx/'files',name))!=row['before']:raise UpdateError('Backup hash mismatch')
    journal['state']='rolling_back';write_json(tx/'journal.json',journal)
    try:
        for row in reversed(journal['files']):
            file=installed_payload(target,row['name'])
            if (digest(file) if file.is_file() else None)==row['before']:continue
            if row['before'] is None:file.unlink(missing_ok=True)
            else:copy_atomic(secure_path(tx/'files',row['name']),file)
        for row in journal['files']:
            file=installed_payload(target,row['name'])
            if (digest(file) if file.is_file() else None)!=row['before']:raise UpdateError('Restored hash mismatch')
        journal['state']='rolled_back';write_json(tx/'journal.json',journal)
    except Exception:
        journal['state']='rollback_failed';write_json(tx/'journal.json',journal)
        raise UpdateError('Rollback failed; manual recovery required') from None


def transaction(target,stage,m,tx,*,replace=os.replace,identity=True,checkpoint=None):
    with backend_mutation_lease(target):
        return _transaction(target,stage,m,tx,replace=replace,identity=identity,checkpoint=checkpoint)


def _transaction(target,stage,m,tx,*,replace=os.replace,identity=True,checkpoint=None):
    check_processes(target)
    rows=check_baseline(target,m,check_identity=identity);tx=no_links(Path(tx).absolute())
    # Preparation is OUTSIDE transactions. A crash here provably cannot have
    # changed a target: only a fully journalled preparation is promoted atomically.
    preparation=secure_path(tx.parent.parent,'preparing/'+tx.name+'-'+uuid4().hex)
    preparation.mkdir(parents=True,exist_ok=False);write_json(preparation/'manifest.json',m)
    journal={'schemaVersion':1,'target':str(Path(target).absolute()),'track':m['track'],'state':'preparing','files':rows}
    write_json(preparation/'journal.json',journal)
    for row in rows:
        source=installed_payload(target,row['name'])
        if row['before'] is not None:
            backup=secure_path(preparation/'files',row['name']);copy_atomic(source,backup)
            if digest(backup)!=row['before']:raise UpdateError('Backup verification failed')
        if checkpoint:checkpoint('backup',row['name'])
    check_processes(target)
    journal['state']='prepared';write_json(preparation/'journal.json',journal)
    tx.parent.mkdir(parents=True,exist_ok=True);os.replace(preparation,tx)
    write_json(tx/'journal.json',journal)
    try:
        check_processes(target);journal['state']='applying';write_json(tx/'journal.json',journal)
        for row in rows:
            file=installed_payload(target,row['name'])
            if (digest(file) if file.is_file() else None)!=row['before']:raise UpdateError('Target changed during update')
            payload=secure_path(stage/'payload',row['name'])
            if digest(payload)!=row['after']:raise UpdateError('Staged payload changed')
            copy_atomic(payload,file,replace)
        for row in rows:
            if digest(installed_payload(target,row['name']))!=row['after']:raise UpdateError('Applied hash mismatch')
        if identity:
            current=globals()['identity'](target)
            if current['track']!=m['track']:raise UpdateError('Applied track mismatch')
            if (current['version'],current['buildId'])!=(m['version'],m['buildId']):raise UpdateError('Applied identity mismatch')
        journal['state']='applied';write_json(tx/'journal.json',journal)
        return tx
    except BusyError:
        journal['state']='aborted_busy';write_json(tx/'journal.json',journal)
        raise
    except Exception as error:
        # Keep only a safe OS error category, never exception text or user paths.
        journal['failure']={'type':type(error).__name__,'winerror':getattr(error,'winerror',None),'errno':getattr(error,'errno',None),'file':row['name']}
        try:write_json(tx/'journal.json',journal)
        except OSError:pass  # A diagnostic write must never prevent rollback.
        try:rollback(target,tx)
        except Exception:
            journal['state']='rollback_failed';write_json(tx/'journal.json',journal)
            raise UpdateError('Apply and rollback failed; manual recovery required') from None
        raise UpdateError('Update failed; original files restored') from None


def cache_for(target):
    installation_id=hashlib.sha256(str(Path(target).absolute()).lower().encode()).hexdigest()[:24]
    return Path(os.environ.get('LOCALAPPDATA',str(Path.home()/'.cache')))/'GenesisNewPYUpdates'/installation_id


def stage_update(target,cache,archive,d,*,identity=True):
    validate_descriptor(d)
    if identity and globals()['identity'](target)['track']!=d['track']:raise UpdateError('Installation/release track mismatch')
    cache=no_links(Path(cache).absolute());cache.mkdir(parents=True,exist_ok=True)
    if (cache/'pending.json').exists():raise BusyError('A verified update is already pending')
    stage=secure_path(cache,'stages/'+d['buildId']+'-'+uuid4().hex)
    stage.mkdir(parents=True)
    stored=stage/'program.zip';copy_atomic(archive,stored)
    m=unpack_verified(stored,d,stage/'verified')
    check_baseline(target,m,check_identity=identity)
    # Pending is published only after every byte, identity and original hash passed.
    write_json(stage/'release.json',d)
    pending={'schemaVersion':1,'target':str(Path(target).absolute()),'track':d['track'],'stage':stage.relative_to(cache).as_posix(),
             'release':d,'state':'verified'}
    write_json(cache/'pending.json',pending);status(cache,'pending_restart',track=d['track'],buildId=d['buildId'])
    return pending


def status(cache,state,**values):
    write_json(secure_path(cache,'status.json'),{'state':state,'time':int(time.time()),**values})


def pending_package(target,cache):
    p=load_json(secure_path(cache,'pending.json'))
    if p.get('target')!=str(Path(target).absolute()) or p.get('state')!='verified' or not re.fullmatch(r'stages/\d{8}\.\d{1,14}-[0-9a-f]{32}',p.get('stage','')):
        raise UpdateError('Invalid pending update')
    d=validate_descriptor(p['release']);stage=secure_path(cache,p['stage'])
    if p.get('track','base')!=d['track']:raise UpdateError('Pending update track mismatch')
    verified=stage/('apply-'+uuid4().hex)
    m=unpack_verified(secure_path(stage,'program.zip'),d,verified)
    return p,verified,m


def recover(target,cache):
    with backend_mutation_lease(target):return _recover(target,cache)


def _recover(target,cache):
    for tx in sorted(secure_path(cache,'transactions').glob('*')):
        if not tx.is_dir():raise UpdateError('Invalid transaction folder')
        journal=load_json(secure_path(tx,'journal.json'))
        if journal.get('state') not in {'prepared','applying','rolling_back','rollback_failed','applied','rolled_back','aborted_busy'}:
            raise UpdateError('Unknown recovery state; manual recovery required')
        if journal.get('state') in {'prepared','applying','rolling_back','rollback_failed'}:
            check_processes(target)
            try:rollback(target,tx)
            except Exception:
                status(cache,'manual_recovery');raise UpdateError('Manual recovery required') from None
            fail_pending(cache,'recovered_after_crash')


def fail_pending(cache,reason):
    pending=secure_path(cache,'pending.json')
    if pending.exists():
        p=load_json(pending);write_json(cache/'failed.json',{'track':p['release']['track'],'buildId':p['release']['buildId'],'reason':reason})
        pending.rename(cache/('failed-'+uuid4().hex+'.json'))
    status(cache,reason)


def engine_patch_state(target,cache):
    config=secure_path(target,H3_PATCH_CONFIG)
    if not config.is_file():return 'existing_engine'
    patch=load_json(config)
    engine=installed_payload(target,H3_WORKFLOW_IDENTITY)
    if not engine.is_file():return 'existing_engine'
    current=digest(engine)
    if current==patch['identity']:return 'applied'
    if current!=patch['baseIdentity']:return 'existing_engine'
    failure=secure_path(cache,'h3-engine-patch-failed.json')
    if failure.is_file() and load_json(failure).get('identity')==patch['identity']:return 'failed'
    return 'pending'


def apply_engine_patch(target,cache):
    if engine_patch_state(target,cache)!='pending':return
    patch=load_json(secure_path(target,H3_PATCH_CONFIG))
    release={**patch['release']}
    installed=identity(target)
    if any(release[key]!=installed[key] for key in ('track','version','buildId')):
        raise UpdateError('H3 engine patch/application mismatch')
    data=secure_path(target,H3_PATCH_DATA)
    stage=secure_path(cache,'h3-engine-stages/'+uuid4().hex)
    stage.mkdir(parents=True)
    archive=stage/'engine.zip'
    try:
        if not 1<=data.stat().st_size<=8*1024*1024:raise UpdateError('Invalid H3 engine patch size')
        archive.write_bytes(base64.b64decode(data.read_bytes(),validate=True))
        m=unpack_verified(archive,release,stage/'verified')
        if set(m['files'])!=H3_ENGINE_PATCH_FILES:
            raise UpdateError('Invalid H3 engine patch paths')
        expected=m['files'][H3_WORKFLOW_IDENTITY]
        if expected['before']!=[patch['baseIdentity']] or expected['sha256']!=patch['identity']:
            raise UpdateError('H3 engine patch identity mismatch')
        check_processes(Path(target).parent)
        transaction(target,stage/'verified',m,
                    secure_path(cache,'transactions/h3-engine-'+uuid4().hex),identity=False)
    except BusyError:
        return
    except Exception:
        unresolved=any(load_json(secure_path(tx,'journal.json')).get('state') in {
            'prepared','applying','rolling_back','rollback_failed'}
            for tx in secure_path(cache,'transactions').glob('*'))
        if unresolved:raise
        write_json(secure_path(cache,'h3-engine-patch-failed.json'),{'identity':patch['identity']})
    finally:
        shutil.rmtree(stage)


def inspect_startup(target,cache,pid):
    try:
        with backend_mutation_lease(target):return _inspect_startup(target,cache,pid)
    except BackendBusyError:return {'action':'blocked','reason':'backend_busy'}


def _inspect_startup(target,cache,pid):
    with installation_lock(cache):
        # A damaged active transaction blocks startup; do not launch partial files.
        try:active=any(load_json(secure_path(tx,'journal.json')).get('state') not in {'applied','rolled_back','aborted_busy'} for tx in secure_path(cache,'transactions').glob('*'))
        except Exception:return {'action':'blocked'}
        if active:
            try:return {'action':'helper','recovery':True,'helper':prepare_helper(Path(__file__),cache)}
            except Exception:return {'action':'blocked'}
        if not (cache/'pending.json').exists():
            if engine_patch_state(target,cache)=='pending':
                check_processes(Path(target).parent,ignore_pid=pid,ignore_descendants=True)
                return {'action':'helper','helper':prepare_helper(Path(__file__),cache)}
            return {'action':'continue'}
        # Electron can start its own utility/GPU children before app.whenReady.
        # Inspect is read-only; ignore only this bootstrap's proven descendants.
        # The detached helper later waits for ALL of them to exit before writing.
        check_processes(target,ignore_pid=pid,ignore_descendants=True)
        try:
            _,stage,m=pending_package(target,cache);check_baseline(target,m)
            return {'action':'helper','helper':prepare_helper(Path(__file__),cache)}
        except UpdateError:
            fail_pending(cache,'verification_failed');return {'action':'continue'}


def prepare_helper(script,cache):
    script=no_links(Path(script).absolute())
    if script.stat().st_size>512*1024:raise UpdateError('Unexpected helper size')
    raw=script.read_bytes();sha=hashlib.sha256(raw).hexdigest()
    name='helpers/helper-'+sha+'-'+uuid4().hex+'.py'
    helper=secure_path(cache,name);helper.parent.mkdir(parents=True,exist_ok=True)
    # Exclusive creation never follows or overwrites a pre-existing helper target.
    with helper.open('xb') as stream:stream.write(raw);stream.flush();os.fsync(stream.fileno())
    if digest(helper)!=sha:raise UpdateError('Helper copy digest mismatch')
    return name


def wait_for_exit(pid,timeout=45):
    if os.name!='nt':
        deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            try:os.kill(pid,0)
            except ProcessLookupError:return
            time.sleep(.1)
        raise BusyError('Bootstrap process did not exit')
    from ctypes import wintypes
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.OpenProcess.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.DWORD];kernel.OpenProcess.restype=wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes=[wintypes.HANDLE,wintypes.DWORD];kernel.CloseHandle.argtypes=[wintypes.HANDLE]
    handle=kernel.OpenProcess(0x100000,False,pid)
    if not handle:
        if kernel.GetLastError()==87:return
        raise BusyError('Cannot wait for bootstrap process')
    try:
        if kernel.WaitForSingleObject(handle,int(timeout*1000))!=0:raise BusyError('Bootstrap process did not exit')
    finally:kernel.CloseHandle(handle)


def apply_pending(target,cache):
    with backend_mutation_lease(target),installation_lock(cache):
        check_processes(target);recover(target,cache)
        if not (cache/'pending.json').exists():return 'no_pending'
        try:
            p,stage,m=pending_package(target,cache)
            tx=secure_path(cache,'transactions/'+m['buildId']+'-'+uuid4().hex)
            transaction(target,stage,m,tx)
            (cache/'pending.json').rename(cache/('applied-'+uuid4().hex+'.json'))
            status(cache,'applied',track=m['track'],buildId=m['buildId'],transaction=tx.name)
            return 'applied'
        except BusyError:status(cache,'busy');raise
        except Exception:
            unresolved=any(load_json(secure_path(tx,'journal.json')).get('state') in {'prepared','applying','rolling_back','rollback_failed'} for tx in secure_path(cache,'transactions').glob('*'))
            fail_pending(cache,'manual_recovery' if unresolved else 'apply_failed')
            if unresolved:raise UpdateError('Manual recovery required') from None
            return 'rolled_back'


def validate_url(url,redirected=False):
    parsed=urlsplit(url)
    if parsed.scheme!='https' or parsed.username or parsed.password or parsed.port not in {None,443} or parsed.fragment or any(x in parsed.path for x in ['..','%','\\']):
        raise UpdateError('Rejected update URL')
    if parsed.hostname=='api.github.com' and parsed.path.startswith('/repos/'+REPOSITORY+'/') and not redirected:return
    if redirected and parsed.hostname in CDN_HOSTS:return
    raise UpdateError('Rejected update host/repository')


def make_request(url,token,redirected,binary=True):
    validate_url(url,redirected)
    headers={'Accept':'application/octet-stream' if binary else 'application/vnd.github+json',
             'User-Agent':'Genesis-program-updater','X-GitHub-Api-Version':'2022-11-28','Accept-Encoding':'identity'}
    if token and not redirected:headers['Authorization']='Bearer '+token
    return Request(url,headers=headers)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*_):return None


def fetch_to(url,destination,limit,token=None,expected_size=None,expected_sha=None,opener=None,binary=True):
    opener=opener or build_opener(NoRedirect())
    response=None
    for redirects in range(4):
        request=make_request(url,token,redirects>0,binary)
        try:response=opener.open(request,timeout=20)
        except HTTPError as error:
            if error.code not in {301,302,303,307,308}:raise UpdateError('GitHub access unavailable') from None
            url=error.headers.get('Location','');error.close();continue
        break
    if response is None:raise UpdateError('Too many redirects')
    destination=no_links(Path(destination).absolute());destination.parent.mkdir(parents=True,exist_ok=True)
    partial=destination.with_name(destination.name+'.'+uuid4().hex+'.partial')
    try:
        with response,partial.open('xb') as out:
            length=response.headers.get('Content-Length')
            if length is not None and (not length.isdigit() or int(length)>limit or expected_size is not None and int(length)!=expected_size):raise UpdateError('Download size mismatch')
            count=0;sha=hashlib.sha256();deadline=time.monotonic()+600
            while chunk:=response.read(1024*1024):
                count+=len(chunk)
                if count>limit or time.monotonic()>deadline:raise UpdateError('Download bounds exceeded')
                sha.update(chunk);out.write(chunk)
            if expected_size is not None and count!=expected_size or expected_sha is not None and sha.hexdigest()!=expected_sha:raise UpdateError('Download digest/size mismatch')
            out.flush();os.fsync(out.fileno())
        os.replace(partial,destination)
    finally:partial.unlink(missing_ok=True)


def runtime_token():
    # Invoked only by the explicit runtime check command. No tests read real credentials.
    token=os.environ.get('GH_TOKEN') or os.environ.get('GITHUB_TOKEN')
    if token:return token
    try:
        proc=subprocess.run(['git','-c','credential.interactive=false','credential','fill'],
            input='protocol=https\nhost=github.com\nusername='+REPOSITORY.split('/')[0]+'\npath='+REPOSITORY+'.git\n\n',text=True,capture_output=True,
            timeout=12,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),
            env={**os.environ,'GIT_TERMINAL_PROMPT':'0','GCM_INTERACTIVE':'Never'})
        if proc.returncode==0:
            for line in proc.stdout.splitlines():
                if line.startswith('password='):return line[9:]
    except (OSError,subprocess.TimeoutExpired):pass
    return None


def asset_digest(asset):
    value=asset.get('digest','')
    if not re.fullmatch(r'sha256:[0-9a-f]{64}',value):raise UpdateError('Release asset lacks GitHub SHA256 digest')
    return value[7:]


def asset_url(asset):
    if type(asset.get('id'))!=int or asset['id']<=0:raise UpdateError('Invalid asset ID')
    expected=API+'/releases/assets/'+str(asset['id'])
    if asset.get('url')!=expected:raise UpdateError('Release asset repository mismatch')
    return expected


def check_github(target,cache,token_provider=runtime_token,fetch=fetch_to):
    with installation_lock(cache):
        if (cache/'pending.json').exists():
            pending=load_json(cache/'pending.json');current=identity(target)
            validate_descriptor(pending['release'],current['track'])
            if pending.get('track','base')!=current['track'] or pending.get('target')!=str(Path(target).absolute()):raise UpdateError('Pending update track/target mismatch')
            status(cache,'pending_restart',track=current['track']);return
        token=token_provider()
        if not token:status(cache,'authentication_required');return
        try:
            current=identity(target);work=secure_path(cache,'downloads/'+uuid4().hex);work.mkdir(parents=True)
            candidates=[]
            for page in range(1,101):
                listing=work/f'releases-{page}.json';fetch(API+f'/releases?per_page=30&page={page}',listing,MAX_JSON,token,binary=False)
                releases=load_json(listing)
                if not isinstance(releases,list) or len(releases)>30:raise UpdateError('Invalid release listing')
                for release in releases:
                    if not isinstance(release,dict):raise UpdateError('Invalid release entry')
                    match=re.fullmatch(current['track']+r'-v(\d+\.\d+\.\d+)-(\d{8}\.\d{1,14})',release.get('tag_name',''))
                    if match and not release.get('draft') and not release.get('prerelease') and newer(*match.groups(),current['version'],current['buildId']):candidates.append((match.groups(),release))
                if len(releases)<30:break
            else:raise UpdateError('Release listing page limit reached')
            if not candidates:status(cache,'up_to_date',track=current['track']);return
            # The manifest carries exact transitive inventories for offline clients.
            candidates.sort(key=lambda x:(tuple(map(int,x[0][0].split('.'))),tuple(map(int,x[0][1].split('.')))),reverse=True)
            (version,build),release=candidates[0]
            if (cache/'failed.json').exists():
                failed=load_json(cache/'failed.json')
                if failed.get('track','base')==current['track'] and failed.get('buildId')==build:status(cache,'failed_update_requires_review',track=current['track']);return
            assets=release.get('assets',[])
            descriptor_name=current['track']+'-update.json'
            descriptors=[a for a in assets if a.get('name')==descriptor_name]
            if len(descriptors)!=1:raise UpdateError('Release metadata missing or duplicate')
            a=descriptors[0];descriptor_file=work/descriptor_name
            if type(a.get('size'))!=int or not 1<=a['size']<=MAX_JSON:raise UpdateError('Metadata size invalid')
            fetch(asset_url(a),descriptor_file,MAX_JSON,token,a['size'],asset_digest(a))
            d=validate_descriptor(load_json(descriptor_file),current['track'])
            if (d['version'],d['buildId'])!=(version,build):raise UpdateError('Release tag mismatch')
            archives=[a for a in assets if a.get('name')==d['package']['name']]
            if len(archives)!=1:raise UpdateError('Release archive missing or duplicate')
            a=archives[0]
            if a.get('size')!=d['package']['size'] or asset_digest(a)!=d['package']['sha256']:raise UpdateError('Asset/manifest digest mismatch')
            archive=work/'program.zip';fetch(asset_url(a),archive,MAX_ARCHIVE,token,a['size'],asset_digest(a))
            stage_update(target,cache,archive,d)
        finally:token=None


def launch(target):
    environment={k:v for k,v in os.environ.items() if k not in {'GH_TOKEN','GITHUB_TOKEN','GENESIS_SESSION_TOKEN','ELECTRON_RUN_AS_NODE'}}
    subprocess.Popen([str(target/'Genesis.exe')],cwd=target,env=environment,stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))


def main():
    parser=argparse.ArgumentParser();parser.add_argument('mode',choices=['inspect','check','helper','bootstrap','rollback'])
    parser.add_argument('--target',required=True);parser.add_argument('--cache');parser.add_argument('--pid',type=int)
    parser.add_argument('--archive');parser.add_argument('--descriptor');parser.add_argument('--transaction')
    options=parser.parse_args();target=no_links(Path(options.target).absolute());cache=no_links(Path(options.cache).absolute()) if options.cache else cache_for(target)
    try:
        if options.mode=='inspect':print(json.dumps(inspect_startup(target,cache,options.pid)))
        elif options.mode=='check':check_github(target,cache)
        elif options.mode=='helper':
            if not options.pid:raise UpdateError('Missing bootstrap process')
            wait_for_exit(options.pid)
            wait_until_idle(target,timeout=15)
            apply_pending(target,cache)
            with backend_mutation_lease(target),installation_lock(cache):
                apply_engine_patch(target,cache)
            launch(target)
        elif options.mode=='bootstrap':
            with installation_lock(cache):
                check_processes(target);recover(target,cache)
                stage_update(target,cache,Path(options.archive),load_json(options.descriptor))
            apply_pending(target,cache)
        else:
            with installation_lock(cache):
                check_processes(target)
                tx=secure_path(cache,'transactions/'+safe_name(options.transaction or ''))
                rollback(target,tx);status(cache,'rolled_back')
        return 0
    except BusyError as error:
        status(cache,'busy',kind='updater_lock' if isinstance(error,LockBusyError) else 'running_program',
               processPid=getattr(error,'pid',None),processFile=getattr(error,'file',None))
        if options.mode=='inspect':print('{"action":"defer"}' if isinstance(error,LockBusyError) else '{"action":"continue"}')
        return 2
    except Exception:
        # Never print exception strings: network errors can contain signed URLs or headers.
        status(cache,'check_unavailable' if options.mode=='check' else 'manual_recovery' if options.mode=='helper' else 'verification_failed')
        if options.mode=='inspect':print('{"action":"continue"}')
        return 1


if __name__=='__main__':raise SystemExit(main())
