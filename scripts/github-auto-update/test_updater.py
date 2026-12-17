"""Focused security and transaction regressions. No credentials or real user data."""
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
from contextlib import contextmanager
from uuid import uuid4
import unittest
import zipfile
from unittest.mock import patch
import io
from urllib.error import HTTPError
import os
import subprocess
import sys
import ctypes

import updater as u

TEMP=Path(os.environ.get('GENESIS_UPDATER_TEST_ROOT',Path(__file__).resolve().parents[2]/'workspace/verification/github-auto-update/tmp'))
TEMP.mkdir(parents=True,exist_ok=True)
@contextmanager
def owned_tempdir():
    folder=TEMP/uuid4().hex
    folder.mkdir()
    yield str(folder)
    # Keep failure-path fixtures inside the owned evidence root.

@contextmanager
def held_program(file):
    from ctypes import wintypes
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.CreateFileW.argtypes=[wintypes.LPCWSTR,wintypes.DWORD,wintypes.DWORD,ctypes.c_void_p,wintypes.DWORD,wintypes.DWORD,wintypes.HANDLE]
    kernel.CreateFileW.restype=wintypes.HANDLE;kernel.CloseHandle.argtypes=[wintypes.HANDLE]
    # Read sharing only: reads/hash checks work, writes/replacement must fail.
    handle=kernel.CreateFileW(str(file),0x80000000,1,None,3,0,None)
    if handle==wintypes.HANDLE(-1).value:raise OSError('Cannot hold owned program fixture')
    try:yield
    finally:kernel.CloseHandle(handle)



class UpdateTests(unittest.TestCase):
    def test_actual_short_lived_windows_lock_allows_atomic_replace(self):
        import threading
        with owned_tempdir() as tmp:
            root=Path(tmp);source=root/'new.exe';destination=root/'installed.exe'
            source.write_bytes(b'new');destination.write_bytes(b'old')
            context=held_program(destination);context.__enter__()
            release=threading.Timer(.25,lambda:context.__exit__(None,None,None));release.start()
            try:u.copy_atomic(source,destination)
            finally:release.join()
            self.assertEqual(destination.read_bytes(),b'new')

    def test_file_edit_during_lock_retry_is_preserved(self):
        with owned_tempdir() as tmp:
            root=Path(tmp);source=root/'new.exe';destination=root/'installed.exe'
            source.write_bytes(b'new');destination.write_bytes(b'old');calls=0
            def blocked_once(src,dst):
                nonlocal calls
                calls+=1
                if calls==1:
                    error=PermissionError(13,'owned fixture');error.winerror=5;raise error
                os.replace(src,dst)
            with patch.object(u.time,'sleep',side_effect=lambda delay:destination.write_bytes(b'external edit')):
                with self.assertRaises(u.UpdateError):u.copy_atomic(source,destination,replace=blocked_once)
            self.assertEqual(destination.read_bytes(),b'external edit')

    def test_windows_paths_and_program_allowlist(self):
        for name in ['/x', '../x', 'a/../x', 'a//x', 'C:/x', '//server/x', 'a\\x',
                     'a:x', 'a.', 'a ', 'CON', 'con.txt', 'a/NUL.py', 'COM1', 'a/./x',
                     'a/\x00x', 'a/\nx', 'a/COM¹.txt']:
            with self.subTest(name=name), self.assertRaises(u.UpdateError):
                u.safe_name(name)
        for name in ['startup.json', 'installation.json', 'data/x', 'models/x',
                     'resources/runtime/python.exe', 'resources/backend/genesis/auth.json',
                     'resources/other.exe', 'resources/updater/evil.py', 'Genesis.exe/other']:
            self.assertFalse(u.allowed_payload(name), name)
        for name in ['Genesis.exe', 'resources/app.asar', 'resources/updater/updater.py', 'resources/update-release.json']:
            self.assertTrue(u.allowed_payload(name), name)

    def test_duplicate_json(self):
        with self.assertRaises(u.UpdateError):
            u.parse_json(b'{"version":"a","version":"b"}')

    def test_https_repo_and_redirect_auth(self):
        for url in ['http://api.github.com/repos/pronisskor/MiniGene/releases',
                    'https://api.github.com/repos/evil/Genesis/releases',
                    'https://api.github.com.evil.test/repos/pronisskor/MiniGene/releases',
                    'https://user@api.github.com/repos/pronisskor/MiniGene/releases',
                    'https://api.github.com:444/repos/pronisskor/MiniGene/releases',
                    'https://api.github.com/repos/pronisskor/MiniGene/releases/../other']:
            with self.subTest(url=url), self.assertRaises(u.UpdateError):
                u.validate_url(url)
        request = u.make_request('https://api.github.com/repos/pronisskor/MiniGene/releases', 'fixture-only', False)
        self.assertTrue(request.has_header('Authorization'))
        redirected = u.make_request('https://release-assets.githubusercontent.com/a?signature=fixture', 'fixture-only', True)
        self.assertFalse(redirected.has_header('Authorization'))
        with self.assertRaises(u.UpdateError):
            u.validate_url('https://evil.test/a', True)

    def fixture(self, folder):
        target=folder/'app'; target.mkdir()
        (target/'Genesis.exe').write_bytes(b'old-exe')
        archive=folder/'program.zip'
        content=b'new-exe'
        (target/'resources/backend/genesis').mkdir(parents=True)
        (target/'resources/backend/genesis/server.py').write_bytes(b'old-backend')
        manifest={'schemaVersion':1,'repository':u.REPOSITORY,'track':'base','version':'0.1.2',
                  'buildId':'20261024.100','runtime':u.RUNTIME,'requires':{'versions':['0.1.1'], 'electron':'41.0.2'},
                  'identityFiles':{},'files':{'Genesis.exe':{'sha256':hashlib.sha256(content).hexdigest(),
                  'size':len(content),'before':[u.digest(target/'Genesis.exe')]}}}
        manifest['files']['resources/backend/genesis/server.py']={'sha256':hashlib.sha256(b'new-backend').hexdigest(),
            'size':11,'before':[u.digest(target/'resources/backend/genesis/server.py')]}
        raw=json.dumps(manifest).encode()
        with zipfile.ZipFile(archive,'w',compression=zipfile.ZIP_DEFLATED) as z:
            z.writestr('UPDATE_MANIFEST.json',raw);z.writestr('payload/Genesis.exe',content)
            z.writestr('payload/resources/backend/genesis/server.py',b'new-backend')
        descriptor={'schemaVersion':1,'repository':u.REPOSITORY,'track':'base','version':'0.1.2','buildId':'20261024.100',
                    'runtime':u.RUNTIME,'manifestSha256':hashlib.sha256(raw).hexdigest(),
                    'package':{'name':'Genesis-base-0.1.2-20261024.100.zip','sha256':u.digest(archive),'size':archive.stat().st_size}}
        return target,archive,manifest,descriptor

    def test_archive_rejects_digest_extra_duplicate_and_symlink(self):
        with owned_tempdir() as tmp:
            root=Path(tmp);target,archive,m,d=self.fixture(root)
            self.assertEqual(u.unpack_verified(archive,d,root/'good')['version'],'0.1.2')
            for index,entry in enumerate(['payload/Genesis.exe','payload/GENESIS.EXE','payload/../startup.json', 'extra']):
                bad=root/f'bad{index}.zip';bad.write_bytes(archive.read_bytes())
                with zipfile.ZipFile(bad,'a') as z:z.writestr(entry,b'evil')
                dx=copy.deepcopy(d);dx['package']['size']=bad.stat().st_size;dx['package']['sha256']=u.digest(bad)
                with self.subTest(entry=entry),self.assertRaises(u.UpdateError):
                    u.unpack_verified(bad,dx,root/f'out{index}')
            link=root/'link.zip'
            with zipfile.ZipFile(link,'w') as z:
                z.writestr('UPDATE_MANIFEST.json',json.dumps(m))
                info=zipfile.ZipInfo('payload/Genesis.exe');info.create_system=3;info.external_attr=0o120777<<16
                z.writestr(info,b'new-exe')
            dx=copy.deepcopy(d);dx['package']['size']=link.stat().st_size;dx['package']['sha256']=u.digest(link)
            with self.assertRaises(u.UpdateError):u.unpack_verified(link,dx,root/'link-out')
            dx=copy.deepcopy(d);dx['package']['sha256']='0'*64
            with self.assertRaises(u.UpdateError):u.unpack_verified(archive,dx,root/'digest-out')

    def test_transaction_failure_restores_and_failed_restore_is_explicit(self):
        with owned_tempdir() as tmp:
            root=Path(tmp);target,archive,m,d=self.fixture(root)
            stage=root/'stage';u.unpack_verified(archive,d,stage)
            replaced=[]
            def fail(source,destination):
                if replaced:raise OSError('fixture second replacement failed')
                os.replace(source,destination);replaced.append(str(destination))
            with self.assertRaises(u.UpdateError):u.transaction(target,stage,m,root/'tx',replace=fail,identity=False)
            self.assertEqual(len(replaced),1)
            self.assertEqual((target/'Genesis.exe').read_bytes(),b'old-exe')
            self.assertEqual((target/'resources/backend/genesis/server.py').read_bytes(),b'old-backend')
            self.assertEqual(u.load_json(root/'tx/journal.json')['state'],'rolled_back')

    def test_actual_restore_failure_and_tampered_journal_scope(self):
        with owned_tempdir() as tmp:
            root=Path(tmp);target,archive,m,d=self.fixture(root);stage=root/'stage'
            u.unpack_verified(archive,d,stage)
            tx=root/'tx'
            def fail(source,destination):
                os.replace(source,destination)
                (tx/'files/Genesis.exe').write_bytes(b'corrupt backup')
                raise OSError('fixture failure after write')
            with self.assertRaisesRegex(u.UpdateError,'rollback failed'):u.transaction(target,stage,m,tx,replace=fail,identity=False)
            self.assertEqual(u.load_json(tx/'journal.json')['state'],'rollback_failed')
            journal=u.load_json(tx/'journal.json');journal['files'][0]['name']='startup.json'
            u.write_json(tx/'journal.json',journal)
            with self.assertRaises(u.UpdateError):u.rollback(target,tx)

    def test_interrupted_preparation_is_outside_active_transactions(self):
        with owned_tempdir() as tmp:
            root=Path(tmp);target,archive,m,d=self.fixture(root);stage=root/'stage';u.unpack_verified(archive,d,stage)
            tx=root/'cache/transactions/test-crash'
            script="import os,sys; from pathlib import Path; import updater as u; u.transaction(Path(sys.argv[1]),Path(sys.argv[2]),u.load_json(Path(sys.argv[2])/'manifest.json'),Path(sys.argv[3]),identity=False,checkpoint=lambda *_:os._exit(91))"
            env={**os.environ,'PYTHONPATH':str(Path(__file__).parent)}
            script="import sys;sys.path.insert(0,sys.argv.pop(1));"+script
            r=subprocess.run([sys.executable,'-I','-B','-c',script,str(Path(__file__).parent),str(target),str(stage),str(tx)],env=env,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            self.assertEqual(r.returncode,91);self.assertFalse(tx.exists())
            u.recover(target,root/'cache')
            self.assertEqual((target/'Genesis.exe').read_bytes(),b'old-exe')
            self.assertTrue(list((root/'cache/preparing').glob('*/journal.json')))

    def test_busy_race_before_replacements_preserves_originals(self):
        with owned_tempdir() as tmp:
            root=Path(tmp);target,archive,m,d=self.fixture(root);stage=root/'stage';u.unpack_verified(archive,d,stage)
            with patch.object(u,'check_processes',side_effect=[None,None,u.BusyError('busy race')]):
                with self.assertRaises(u.BusyError):u.transaction(target,stage,m,root/'cache/transactions/tx',identity=False)
            self.assertEqual((target/'Genesis.exe').read_bytes(),b'old-exe')
            self.assertEqual(u.load_json(root/'cache/transactions/tx/journal.json')['state'],'aborted_busy')

    def test_actual_windows_locked_second_file_restores_first_file(self):
        with owned_tempdir() as tmp:
            root=Path(tmp);target,z,m,d=self.fixture(root);stage=root/'stage';u.unpack_verified(z,d,stage)
            with held_program(target/'resources/backend/genesis/server.py'):
                with self.assertRaises(u.UpdateError):u.transaction(target,stage,m,root/'tx',identity=False)
            self.assertEqual((target/'Genesis.exe').read_bytes(),b'old-exe')
            self.assertEqual((target/'resources/backend/genesis/server.py').read_bytes(),b'old-backend')
            self.assertEqual(u.load_json(root/'tx/journal.json')['state'],'rolled_back')

    def test_actual_windows_restore_write_failure_is_not_success(self):
        with owned_tempdir() as tmp:
            root=Path(tmp);target,z,m,d=self.fixture(root);stage=root/'stage';u.unpack_verified(z,d,stage)
            held=[];count=0
            def replace(source,destination):
                nonlocal count
                count+=1
                if count==2:raise OSError('Fixture second-file failure')
                os.replace(source,destination)
                context=held_program(destination);context.__enter__();held.append(context)
            try:
                with self.assertRaisesRegex(u.UpdateError,'rollback failed'):u.transaction(target,stage,m,root/'tx',identity=False,replace=replace)
                self.assertEqual(u.load_json(root/'tx/journal.json')['state'],'rollback_failed')
                self.assertEqual((target/'Genesis.exe').read_bytes(),b'new-exe')
            finally:
                for context in held:context.__exit__(None,None,None)
            u.rollback(target,root/'tx')
            self.assertEqual((target/'Genesis.exe').read_bytes(),b'old-exe')

    def test_crash_recovery_and_tampered_backup_refusal(self):
        with owned_tempdir() as tmp:
            root=Path(tmp);target,archive,m,d=self.fixture(root)
            stage=root/'stage';u.unpack_verified(archive,d,stage)
            u.transaction(target,stage,m,root/'tx',identity=False)
            journal=u.load_json(root/'tx/journal.json');journal['state']='applying'
            u.write_json(root/'tx/journal.json',journal)
            u.rollback(target,root/'tx')
            self.assertEqual((target/'Genesis.exe').read_bytes(),b'old-exe')
            (root/'tx/files/Genesis.exe').write_bytes(b'bad')
            with self.assertRaises(u.UpdateError):u.rollback(target,root/'tx')

    def test_no_partial_pending_and_busy_preserves_pending(self):
        with owned_tempdir() as tmp:
            root=Path(tmp);target,archive,m,d=self.fixture(root)
            cache=root/'cache'
            u.stage_update(target,cache,archive,d,identity=False)
            self.assertTrue((cache/'pending.json').is_file())
            self.assertEqual((target/'Genesis.exe').read_bytes(),b'old-exe')
            with self.assertRaises(u.BusyError):u.check_processes(target,[{'pid':999,'path':str(target/'Genesis.exe')}])
            self.assertTrue((cache/'pending.json').exists())

    def test_versions_runtime_and_bounds(self):
        self.assertTrue(u.newer('0.1.2','20261024.100','0.1.1','20261016.1'))
        self.assertFalse(u.newer('0.1.2','20261024.100','0.1.2','20261024.100'))
        self.assertTrue(u.newer('0.1.2','20261024.101','0.1.2','20261024.100'))
        self.assertFalse(u.newer('0.1.1','20261025.999','0.1.2','20261024.100'))
        with owned_tempdir() as tmp:
            target,z,m,d=self.fixture(Path(tmp))
            for key,value in [('track','minimax'),('version','../bad'),('runtime',{}),('buildId','same')]:
                dx=copy.deepcopy(d);dx[key]=value
                with self.subTest(key=key),self.assertRaises(u.UpdateError):u.validate_descriptor(dx)
            d['package']['size']=u.MAX_ARCHIVE+1
            with self.assertRaises(u.UpdateError):u.validate_descriptor(d)

    def test_http_redirect_size_digest_partial_and_header_boundaries(self):
        class Response(io.BytesIO):
            def __init__(self,data,headers):super().__init__(data);self.headers=headers
        class Opener:
            def __init__(self,location='https://release-assets.githubusercontent.com/f?signature=fixture',data=b'abc',length='3'):
                self.requests=[];self.location=location;self.data=data;self.length=length
            def open(self,request,timeout):
                self.requests.append(request)
                if len(self.requests)==1:raise HTTPError(request.full_url,302,'redirect',{'Location':self.location},None)
                return Response(self.data,{'Content-Length':self.length})
        with owned_tempdir() as tmp:
            root=Path(tmp);opener=Opener();dest=root/'good'
            u.fetch_to(u.API+'/releases/assets/1',dest,10,'fixture-only',3,hashlib.sha256(b'abc').hexdigest(),opener)
            self.assertEqual(dest.read_bytes(),b'abc')
            self.assertTrue(opener.requests[0].has_header('Authorization'));self.assertFalse(opener.requests[1].has_header('Authorization'))
            variants=[Opener(location='https://evil.test/f'),Opener(data=b'abcde',length='5'),Opener(data=b'ab',length='3'),Opener(data=b'evil',length='3')]
            for index,opener in enumerate(variants):
                dest=root/f'bad{index}'
                with self.assertRaises(u.UpdateError):u.fetch_to(u.API+'/releases/assets/1',dest,4,'fixture-only',3,hashlib.sha256(b'abc').hexdigest(),opener)
                self.assertFalse(dest.exists());self.assertFalse(list(root.glob('*.partial')))

    def test_reparse_ancestor_and_exclusive_updater_lock(self):
        with owned_tempdir() as tmp:
            root=Path(tmp)
            with u.installation_lock(root/'cache'):
                with self.assertRaises(u.BusyError):
                    with u.installation_lock(root/'cache'):pass
            # Windows junction exercises an actual ancestor, including above root.
            destination=root/'real';destination.mkdir();link=root/'linked'
            r=subprocess.run(['cmd.exe','/c','mklink','/J',str(link),str(destination)],capture_output=True)
            self.assertEqual(r.returncode,0,r.stderr.decode(errors='replace'))
            try:
                with self.assertRaises(u.UpdateError):u.secure_path(link/'child','resources/app.asar')
            finally:os.rmdir(link)


class HelperAndBaselineTests(unittest.TestCase):
    fixture=UpdateTests.fixture
    def test_authentication_lookup_is_noninteractive_and_missing_auth_is_safe(self):
        class Result:
            returncode=0
            stdout='username=fixture\npassword=fixture-only\n'
        with patch.dict(os.environ,{},clear=True),patch.object(u.subprocess,'run',return_value=Result()) as invoked:
            self.assertEqual(u.runtime_token(),'fixture-only')
            args,kwargs=invoked.call_args
            self.assertEqual(args[0][:3],['git','-c','credential.interactive=false'])
            self.assertEqual(kwargs['env']['GIT_TERMINAL_PROMPT'],'0');self.assertEqual(kwargs['env']['GCM_INTERACTIVE'],'Never')
        with owned_tempdir() as tmp:
            u.check_github(Path(tmp)/'unused',Path(tmp)/'cache',token_provider=lambda:None)
            self.assertEqual(u.load_json(Path(tmp)/'cache/status.json')['state'],'authentication_required')

    def test_inspection_ignores_only_own_bootstrap_descendants(self):
        with owned_tempdir() as tmp:
            target=Path(tmp)
            own=[{'pid':100,'parentPid':1,'path':str(target/'Genesis.exe')},
                 {'pid':101,'parentPid':100,'path':str(target/'Genesis.exe')},
                 {'pid':102,'parentPid':101,'path':str(target/'Genesis.exe')}]
            u.check_processes(target,own,ignore_pid=100,ignore_descendants=True)
            with self.assertRaises(u.BusyError):u.check_processes(target,own,ignore_pid=100)
            own.append({'pid':200,'parentPid':1,'path':str(target/'Genesis.exe')})
            with self.assertRaises(u.BusyError):u.check_processes(target,own,ignore_pid=100,ignore_descendants=True)
    def test_helper_exclusive_copy_rejects_linked_target(self):
        with owned_tempdir() as tmp:
            root=Path(tmp);script=root/'installed.py';script.write_bytes(b'# owned helper fixture\n')
            cache=root/'cache';(cache/'helpers').mkdir(parents=True)
            class Fixed:
                hex='1'*32
            expected='helper-'+u.digest(script)+'-'+Fixed.hex+'.py'
            protected=root/'protected';protected.mkdir();(protected/'sentinel').write_bytes(b'keep')
            link=cache/'helpers'/expected
            r=subprocess.run(['cmd.exe','/c','mklink','/J',str(link),str(protected)],capture_output=True)
            self.assertEqual(r.returncode,0,r.stderr.decode(errors='replace'))
            try:
                with patch.object(u,'uuid4',return_value=Fixed()):
                    with self.assertRaises(u.UpdateError):u.prepare_helper(script,cache)
                self.assertEqual((protected/'sentinel').read_bytes(),b'keep')
            finally:os.rmdir(link)
            helper=u.prepare_helper(script,cache)
            self.assertEqual(u.digest(cache/helper),u.digest(script))

    def test_exact_transitive_baseline_rejects_mixed_known_files(self):
        with owned_tempdir() as tmp:
            root=Path(tmp);target,z,m,d=self.fixture(root)
            first={name:row['before'][0] for name,row in m['files'].items()}
            m['requires']['buildIds']=['20261016.1'];m['baselines']=[{'version':'0.1.1','buildId':'20261016.1','files':first}]
            with patch.object(u,'identity',return_value={'version':'0.1.1','buildId':'20261016.1','track':'base'}):
                self.assertEqual(len(u.check_baseline(target,m)),2)
                (target/'Genesis.exe').write_bytes(b'new-exe')
                m['files']['Genesis.exe']['before'].append(m['files']['Genesis.exe']['sha256'])
                with self.assertRaises(u.UpdateError):u.check_baseline(target,m)


if __name__=='__main__':unittest.main(verbosity=2)
