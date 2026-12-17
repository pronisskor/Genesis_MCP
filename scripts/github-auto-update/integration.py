"""Real Windows packaged-main/preload restart/apply/rollback test in a fresh root.

No user UI, backend, GPU, network, credential lookup, or existing process control.
Only processes launched here are waited for; none are terminated.
"""
import json
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from unittest.mock import patch
from uuid import uuid4
import updater as u
from prepare_previous import prepare

ROOT=Path(__file__).resolve().parents[2]


def run(args,environment=None,timeout=90):
    if os.name=='nt' and Path(args[0]).name.casefold()=='powershell.exe':
        # Python can inherit PowerShell 7's module list unchanged. Windows
        # PowerShell then finds incompatible Utility modules before its own.
        # Scope this correction to the owned bootstrap child, never the app.
        system_ps=Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0'
        args=[str(system_ps/'powershell.exe'),*args[1:]]
        environment={**(os.environ if environment is None else environment),'PSModulePath':str(system_ps/'Modules')}
    r=subprocess.run(args,cwd=ROOT,env=environment,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
        timeout=timeout,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if r.returncode:raise AssertionError('Isolated command failed: '+str(args[0])+'; exit '+str(r.returncode)+'; '+r.stderr.decode(errors='replace')[:800])
    return r


def run_packager(arguments,environment=None,timeout=120):
    # Embedded Python's ._pth intentionally excludes the script directory.
    # Add only our reviewed sibling-module directory, preserving argv as data.
    bootstrap="import runpy,sys;from pathlib import Path;script=Path(sys.argv.pop(1)).resolve();sys.path.insert(0,str(script.parent));sys.argv[0]=str(script);runpy.run_path(str(script),run_name='__main__')"
    return run([sys.executable,'-I','-B','-c',bootstrap,str(ROOT/'scripts/github-auto-update/package.py'),*arguments],environment,timeout)


def wait(file,timeout=60):
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        if file.exists():return u.load_json(file)
        time.sleep(.2)
    raise AssertionError('Isolated startup evidence timed out: '+str(file))


def prepare_install(base,target):
    target.mkdir(parents=True)
    support=base if (base/'version').is_file() else Path(os.environ['GENESIS_TEST_RUNTIME_BASE'])
    # Reuse Electron support files and minimal existing stdlib interpreter only.
    # No model/runtime site-packages or account configuration are copied.
    for f in support.iterdir():
        if f.is_file() and (f.suffix in {'.dll','.pak','.bin'} or f.name in {'Genesis.exe','version','icudtl.dat','LICENSE.electron.txt','LICENSES.chromium.html','vk_swiftshader_icd.json'}):
            shutil.copyfile(f,target/f.name)
    shutil.copytree(support/'locales',target/'locales')
    (target/'resources').mkdir()
    shutil.copyfile(base/'resources/app.asar',target/'resources/app.asar')
    shutil.copyfile(support/'resources/default_app.asar',target/'resources/default_app.asar')
    if (base/'resources/backend').exists():shutil.copytree(base/'resources/backend',target/'resources/backend')
    for name in ['resources/updater/updater.py','resources/update-release.json']:
        if (base/name).exists():
            (target/name).parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(base/name,target/name)
    runtime=target/'resources/runtime';runtime.mkdir()
    for f in (support/'resources/runtime').iterdir():
        if f.is_file() and (f.suffix in {'.dll','.pyd','.zip'} or f.name in {'python.exe','python313._pth'}):shutil.copyfile(f,runtime/f.name)
    u.write_json(target/'startup.json',{'schema_version':1,'data_root':'fixture-data'})
    u.write_json(target/'installation.json',{'schema_version':1,'model_root':'fixture-models'})
    (target/'fixture-models').mkdir();(target/'fixture-models/keep.txt').write_text('owned fixture, no weights')
    # Embedded python313._pth may refer to stdlib directories; its bytes remain exact.


def main(base,first_build,out,track='base'):
    base=base.absolute();first_build=first_build.absolute();out=out.absolute()
    track=u.release_track(track)
    if os.name!='nt':raise AssertionError('Windows integration required')
    if out.exists():raise AssertionError('Fresh isolated integration root required')
    out.mkdir(parents=True);target=out/'install';prepare_install(base,target)
    cache=u.cache_for(target)
    # Cache and Electron profile are redirected to this fresh test root.
    environment={k:v for k,v in os.environ.items() if k not in {'GH_TOKEN','GITHUB_TOKEN','GENESIS_SESSION_TOKEN','ELECTRON_RUN_AS_NODE'}}
    environment.update(LOCALAPPDATA=str(out/'local'),APPDATA=str(out/'roaming'),GENESIS_DATA_ROOT=str(out/'data'),
        GENESIS_UPDATE_TEST_ROOT=str(out),GENESIS_UPDATE_TEST_HOLD_MS='0',GENESIS_UPDATES_DISABLED='0')
    os.environ['LOCALAPPDATA']=environment['LOCALAPPDATA'];cache=u.cache_for(target)
    before={name:u.digest(target/name) for name in u.load_json(first_build/'verified-archive/manifest.json')['identityFiles']}
    originals={name:u.digest(target/name) for name in ['Genesis.exe','resources/app.asar']}
    personal_before={name:u.digest(target/name) for name in ['startup.json','installation.json','fixture-models/keep.txt']}
    original_identity=u.identity(target)
    assert original_identity['track']==track,'Integration baseline track mismatch'
    # Bootstrap the verified previous same-track program using the generated PowerShell script.
    descriptor=u.validate_descriptor(u.load_json(first_build/'assets'/(track+'-update.json')),track)
    bootstrap=out/'bootstrap';shutil.copytree(first_build/'bootstrap',bootstrap)
    shutil.copyfile(first_build/'assets'/descriptor['package']['name'],bootstrap/descriptor['package']['name'])
    run(['powershell.exe','-NoProfile','-ExecutionPolicy','Bypass','-File',str(bootstrap/'Bootstrap.ps1'),'-Target',str(target)],environment,120)
    assert u.identity(target)=={'version':descriptor['version'],'buildId':descriptor['buildId'],'track':track}
    first=u.identity(target)
    probe=out/'data/probe.json'
    p=subprocess.Popen([str(target/'Genesis.exe')],cwd=target,env=environment,stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    evidence=wait(probe);assert evidence['preload'] and evidence['packaged'] and not evidence['backendStarted']
    assert p.wait(timeout=30)==0;probe.rename(out/'probe-first.json');u.wait_until_idle(target,timeout=15)
    environment['GENESIS_UPDATE_TEST_HOLD_MS']='2000'
    p=subprocess.Popen([str(target/'Genesis.exe')],cwd=target,env=environment,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    primary=wait(probe)
    duplicate_environment={**environment,'GENESIS_DATA_ROOT':str(out/'duplicate-data')}
    duplicate=subprocess.Popen([str(target/'Genesis.exe')],cwd=target,env=duplicate_environment,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    assert duplicate.wait(timeout=15)==0 and not (out/'duplicate-data/probe.json').exists()
    assert p.wait(timeout=30)==0;probe.rename(out/'probe-single-instance.json');u.wait_until_idle(target,timeout=15)
    environment['GENESIS_UPDATE_TEST_HOLD_MS']='0'
    # A second actual ASAR/EXE pair with a distinct build ID, no recompilation drift.
    parts=first['buildId'].split('.');second_id=parts[0]+'.'+str(int(parts[1])+1)
    second_build=out/'second-build'
    previous_program=prepare(first_build/'assets',out/'previous-program',track)
    assert not (previous_program/'resources/runtime').exists()
    run(['node','-e',"require('./scripts/github-auto-update/build.cjs').build(process.argv[1],process.argv[2],process.argv[3],false,process.argv[4]).catch(e=>{console.error(e);process.exitCode=1})",str(previous_program),str(second_build),second_id,track],environment,120)
    run_packager(['--base',str(previous_program),'--build',str(second_build),'--track',track],environment,120)
    second=u.load_json(second_build/'assets'/(track+'-update.json'))
    # Offline old base skips the first release and installs the newest directly.
    offline=out/'offline-install';prepare_install(base,offline);offline_cache=out/'offline-cache'
    with u.installation_lock(offline_cache):u.stage_update(offline,offline_cache,second_build/'assets'/second['package']['name'],second)
    assert u.apply_pending(offline,offline_cache)=='applied'
    assert u.identity(offline)['buildId']==second_id
    modified=out/'modified-install';prepare_install(base,modified)
    with (modified/'resources/app.asar').open('ab') as stream:stream.write(b'unknown local change')
    try:u.stage_update(modified,out/'modified-cache',second_build/'assets'/second['package']['name'],second);raise AssertionError('Unknown local change accepted')
    except u.UpdateError:pass
    old={name:u.digest(target/name) for name in u.load_json(second_build/'verified-archive/manifest.json')['files']}
    with u.installation_lock(cache):u.stage_update(target,cache,second_build/'assets'/second['package']['name'],second)
    assert old=={name:u.digest(target/name) for name in old} # Download/stage never changes app.
    assert (cache/'pending.json').exists()
    # Busy process: actual packaged app remains running; no replacement/termination.
    environment['GENESIS_UPDATES_DISABLED']='1';environment['GENESIS_UPDATE_TEST_HOLD_MS']='2500'
    p=subprocess.Popen([str(target/'Genesis.exe')],cwd=target,env=environment,stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    wait(probe)
    try:u.apply_pending(target,cache);raise AssertionError('Busy target accepted')
    except u.BusyError:pass
    assert (cache/'pending.json').exists() and old=={name:u.digest(target/name) for name in old}
    assert p.wait(timeout=30)==0;probe.rename(out/'probe-busy.json')
    u.wait_until_idle(target,timeout=15)
    # Next explicit restart runs the SAME packaged main, exits bootstrap, detached
    # hidden helper waits for exit, applies, launches updated same production preload.
    environment['GENESIS_UPDATES_DISABLED']='0';environment['GENESIS_UPDATE_TEST_HOLD_MS']='0'
    p=subprocess.Popen([str(target/'Genesis.exe')],cwd=target,env=environment,stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    assert p.wait(timeout=45)==0
    updated=wait(probe,90);assert updated['build']['buildId']==second_id and updated['pid']!=p.pid and updated['preload']
    # Wait for owned relaunched probe to close naturally.
    deadline=time.monotonic()+30
    while any(row['path'].casefold()==str(target/'Genesis.exe').casefold() for row in u.windows_processes()):
        if time.monotonic()>deadline:raise AssertionError('Owned probe did not exit naturally')
        time.sleep(.2)
    assert not (cache/'pending.json').exists();assert u.load_json(cache/'status.json')['state']=='applied'
    assert before=={name:u.digest(target/name) for name in before}
    # Actual Windows rollback restores every original updated file hash.
    tx=max((cache/'transactions').iterdir(),key=lambda p:p.stat().st_mtime)
    copy_atomic = u.copy_atomic
    def traced_copy(source, destination):
        try:
            return copy_atomic(source, destination)
        except OSError as error:
            print('ROLLBACK_COPY_FAILED', Path(destination).relative_to(target).as_posix(),
                  type(error).__name__, getattr(error, 'winerror', None), flush=True)
            raise
    try:
        with u.installation_lock(cache), patch.object(u, 'copy_atomic', traced_copy):
            u.rollback(target,tx)
    except u.UpdateError:
        try:
            journal=u.load_json(tx/'journal.json')
            remaining=[row['name'] for row in journal['files']
                       if (u.digest(target/row['name']) if (target/row['name']).is_file() else None)!=row['before']]
            u.write_json(out/'rollback-failure.json', {'state':journal['state'],'remaining':remaining,
                'ownedProcesses':[row for row in u.windows_processes() if Path(row['path']).is_relative_to(out)]})
            print('ROLLBACK_REMAINING', remaining, flush=True)
        except Exception as error:
            print('ROLLBACK_DIAGNOSTIC_FAILED', type(error).__name__, getattr(error, 'winerror', None), flush=True)
        raise
    assert old=={name:u.digest(target/name) for name in old}
    assert personal_before=={name:u.digest(target/name) for name in personal_before}
    # Crash recovery: verified applied transaction marked interrupted, then recover.
    probe.rename(out/'probe-second.json')
    with u.installation_lock(cache):
        u.stage_update(target,cache,second_build/'assets'/second['package']['name'],second)
    assert u.apply_pending(target,cache)=='applied'
    tx=max((cache/'transactions').iterdir(),key=lambda p:p.stat().st_mtime)
    journal=u.load_json(tx/'journal.json');journal['state']='applying';u.write_json(tx/'journal.json',journal)
    with u.installation_lock(cache):u.recover(target,cache)
    assert old=={name:u.digest(target/name) for name in old}
    result={'passed':True,'track':track,'bootstrapFrom':original_identity,'first':first,'nextBuildId':second_id,
        'samePackagedMainAndProductionPreload':True,'stageLeftAppUnchanged':True,'actualBusyTargetRefused':True,
        'nextExplicitRestartApplied':True,'bootstrapPid':p.pid,'updatedPid':updated['pid'],'actualWindowsRollbackHashMatched':True,
        'actualCrashJournalRecovery':True,'singleApplicationCoordination':True,'personalFixtureHashesPreserved':personal_before,
        'offlineClientSkippedIntermediateRelease':True,'unknownModifiedClientRejected':True,
        'previousReleaseProgramOnlyBuildChain':True,'runtimeIdentityHashesPreserved':before,'originalProgramHashes':originals,
        'network':'fixtures only','backend':'not started; isolated startup probe','gpu':False,'userGuiControlled':False,
        'cache':str(cache),'target':str(target)}
    u.write_json(out/'INTEGRATION.json',result)
    print('ACTUAL_WINDOWS_BOOTSTRAP_NEXT_RESTART_PRELOAD_BUSY_ROLLBACK_RECOVERY_PASS')


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('base',type=Path);p.add_argument('first_build',type=Path);p.add_argument('out',type=Path)
    p.add_argument('--track',choices=sorted(u.TRACKS),default=os.environ.get('GENESIS_RELEASE_TRACK','base'));a=p.parse_args()
    main(a.base,a.first_build,a.out,a.track)
