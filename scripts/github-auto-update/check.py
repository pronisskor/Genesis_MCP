"""Owned check orchestration. All output/temporary files stay under this source."""
from datetime import datetime,timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import traceback
import argparse
from uuid import uuid4
import updater as u
from prepare_previous import prepare

ROOT=Path(__file__).resolve().parents[2]
E=ROOT/'workspace/verification/github-auto-update'
M=ROOT/'docs/maintenance/2026-10-25-automatic-release'


def command(name,args,run,env):
    log=run/(name+'.log')
    with log.open('wb') as stream:
        result=subprocess.run(args,cwd=ROOT,env=env,stdin=subprocess.DEVNULL,stdout=stream,stderr=subprocess.STDOUT,
            timeout=1100,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if result.returncode:raise AssertionError(name+' failed; see '+str(log.relative_to(ROOT)))
    print(name+'_PASS',flush=True)
    return {'name':name,'command':args,'exitCode':result.returncode,'log':str(log.relative_to(ROOT)),'sha256':u.digest(log)}


def main(hosted=False,track='base',baseline=None,previous=None,seed_baseline=False,evidence_root=None,build_output=None,migration_baseline=False):
    track=u.release_track(track)
    evidence=(Path(evidence_root) if evidence_root else E if track=='base' else ROOT/'workspace/verification/minimax-common-update/updater').absolute()
    evidence.mkdir(parents=True,exist_ok=True)
    if track=='base':M.mkdir(parents=True,exist_ok=True)
    run=evidence/('run-'+datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')+'-'+uuid4().hex[:6]);run.mkdir()
    env={k:v for k,v in os.environ.items() if k not in {'GH_TOKEN','GITHUB_TOKEN','GENESIS_SESSION_TOKEN','ELECTRON_RUN_AS_NODE'}}
    env.update(PYTHONDONTWRITEBYTECODE='1',TEMP=str(run/'tmp'),TMP=str(run/'tmp'))
    (run/'tmp').mkdir()
    environment=ROOT.parent/'environment.json'
    baseline=baseline or os.environ.get('GENESIS_RELEASE_BASELINE')
    source=Path(u.load_json(environment)['source']) if environment.exists() else None
    previous=previous or os.environ.get('GENESIS_RELEASE_PREVIOUS_ASSETS')
    if track!='base' and not previous and not baseline:raise u.UpdateError('Explicit MiniMax seed baseline or previous assets required')
    if not previous and not baseline and source is None:raise u.UpdateError('Explicit base baseline or previous assets required')
    base=prepare(Path(previous).absolute(),run/'previous',track) if previous else Path(baseline).absolute() if baseline else source/'build/releases/base/0.1.1-20261016.1/win-unpacked'
    support=base if (base/'version').is_file() else Path(os.environ['GENESIS_TEST_RUNTIME_BASE'])
    processes=[r for r in u.windows_processes() if Path(r['path']).name.casefold()=='genesis.exe' and not Path(r['path']).is_relative_to(ROOT)]
    protected=['Genesis.exe','resources/app.asar','resources/runtime/python.exe','resources/runtime/python313.dll','resources/runtime/python313.zip']
    before={name:u.digest(u.secure_path(support,name)) for name in protected}
    u.write_json(run/'ORIGINAL_BEFORE.json',{'processes':processes,'protectedHashes':before,'baseline':str(base),'runtimeSupport':str(support)})
    env.update(GENESIS_RELEASE_TRACK=track,GENESIS_UPDATER_TEST_ROOT=str(run/'unit-fixtures'))
    u.write_json(evidence/'LATEST.json',{'run':str(run.relative_to(ROOT)),'track':track})
    checks=[]
    try:
        checks.append(command('UNIT',[sys.executable,'-B','scripts/github-auto-update/test_updater.py'],run,env))
        checks.append(command('TRACK_BOUNDARIES',[sys.executable,'-B','scripts/github-auto-update/test_tracks.py'],run,env))
        checks.append(command('TRACK_PACKAGING',[sys.executable,'-B','scripts/github-auto-update/test_package_tracks.py'],run,env))
        checks.append(command('BOOTSTRAP_ENVIRONMENT',[sys.executable,'-B','scripts/github-auto-update/test_integration_environment.py'],run,env))
        checks.append(command('SOURCE_POLICY',[sys.executable,'-B','scripts/github-auto-update/source_policy.py','--out',str(run/'SOURCE.json')],run,env))
        checks.append(command('SOURCE_GIT_INDEX',[sys.executable,'-B','scripts/github-auto-update/source_index.py',str(run/'source-index')],run,env))
        checks.append(command('STARTUP_CONTROLLER',['node','scripts/github-auto-update/controller.test.cjs',str(run/'controller'),sys.executable],run,env))
        build_id=os.environ.get('GENESIS_BUILD_ID') or datetime.now(timezone.utc).strftime('%Y%m%d.%H%M%S%f')
        build=(Path(build_output) if build_output else ROOT/'build/github-auto-update'/build_id if track=='base' else ROOT/'build/github-auto-update'/track/build_id).absolute()
        checks.append(command('TYPES_COMPILE_PACKAGE_BUILD',['node','scripts/github-auto-update/build.cjs',str(base),str(build),build_id,track],run,env))
        checks.append(command('PACKAGE',[sys.executable,'-B','scripts/github-auto-update/package.py','--base',str(base),'--build',str(build),'--track',track,*(['--seed-baseline'] if seed_baseline else []),*(['--migration-baseline'] if migration_baseline else [])],run,env))
        # Electron single-instance/profile paths must stay short in deep checkouts.
        windows=ROOT/'build'/('w-'+uuid4().hex[:8])
        checks.append(command('WINDOWS_INTEGRATION',[sys.executable,'-B','scripts/github-auto-update/integration.py',str(base),str(build),str(windows),'--track',track],run,env))
        after={name:u.digest(u.secure_path(support,name)) for name in protected}
        current_pids={r['pid'] for r in u.windows_processes()}
        assert all(r['pid'] in current_pids for r in processes),'Original Genesis process exited during checks'
        drift={name:{'before':value,'after':after[name]} for name,value in before.items() if after[name]!=value}
        # Concurrent source/deployment worker drift is reported, never overwritten.
        snapshot={};comparison=ROOT.parent/'baseline.json'
        if source and comparison.exists():
            for name,sha in u.load_json(comparison).items():
                f=source/name
                if f.is_file() and u.digest(f)!=sha:snapshot[name]={'baseline':sha,'current':u.digest(f)}
        receipt={'passed':True,'track':track,'version':u.load_json(ROOT/'package.json')['version'],'buildId':build_id,'build':str(build.relative_to(ROOT)),
                 'checks':checks,'package':u.load_json(build/'PACKAGE.json'),'integration':str((windows/'INTEGRATION.json').relative_to(ROOT)),
                 'hostedBuild':hosted,'sourceCommit':subprocess.run(['git','rev-parse','HEAD'],cwd=ROOT,capture_output=True,check=True,text=True).stdout.strip(),
                 'sourceInventory':str((run/'SOURCE.json').relative_to(ROOT)),
                 'runtimeSupportOrigin':'ci-owned-public' if hosted else 'explicit-local-test-support',
                 'originalGenesisPidsPreserved':processes,'canonicalProgramDrift':drift,'canonicalSourceDrift':snapshot,
                 'canonicalFilesWritten':False,'published':False,'deployedToExistingInstallation':False,'credentialsReadByTests':False}
        u.write_json(run/'CHECK.json',receipt)
        if track=='base':u.write_json(M/'VERIFICATION.json',receipt)
        print('ALL_REQUIRED_UPDATER_CHECKS_PASSED',flush=True)
    except Exception as error:
        u.write_json(run/'FAILED.json',{'passed':False,'checks':checks,'error':str(error),'traceback':traceback.format_exc()})
        print(str(error),file=sys.stderr);raise


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--hosted',action='store_true')
    p.add_argument('--track',choices=sorted(u.TRACKS),default=os.environ.get('GENESIS_RELEASE_TRACK','base'))
    p.add_argument('--baseline');p.add_argument('--previous-assets');p.add_argument('--seed-baseline',action='store_true')
    p.add_argument('--evidence-root');p.add_argument('--build-output');p.add_argument('--migration-baseline',action='store_true');a=p.parse_args()
    main(a.hosted,a.track,a.baseline,a.previous_assets,a.seed_baseline,a.evidence_root,a.build_output,a.migration_baseline)
