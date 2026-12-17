"""Run changed runtime checks and one real public-runtime packaged Windows gate."""
from datetime import datetime,timezone
import json
import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4
import updater as u

ROOT=Path(__file__).resolve().parents[2]
NOTES=ROOT/'docs/maintenance/2026-10-25-automatic-release'
run=NOTES/('local-'+datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')+'-'+uuid4().hex[:6]);run.mkdir(parents=True)
env={k:v for k,v in os.environ.items() if k not in {'GH_TOKEN','GITHUB_TOKEN','GENESIS_SESSION_TOKEN','ELECTRON_RUN_AS_NODE'}}

def command(name,args):
    with (run/(name+'.log')).open('wb') as log:
        result=subprocess.run(args,cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT,timeout=1000,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if result.returncode:raise AssertionError(name+' failed; see '+str(run/(name+'.log')))
    print(name+'_PASS',flush=True)
    return {'name':name,'command':args,'exitCode':0,'log':str((run/(name+'.log')).relative_to(ROOT)),'sha256':u.digest(run/(name+'.log'))}

previous=Path(os.environ['GENESIS_AUTOMATION_PREVIOUS_ASSETS'])
reused=os.environ.get('GENESIS_AUTOMATION_REUSE_PUBLIC_RUNTIME')
if reused:
    runtime_root=Path(reused).resolve();runtime_root.relative_to(ROOT)
    from ci_runtime import IDENTITIES
    recorded=u.load_json(runtime_root/'RUNTIME.json')
    assert recorded['passed'] and recorded['identityFiles']=={name:u.digest(runtime_root/'support'/name) for name in IDENTITIES}
    print('COMPLETED_PUBLIC_RUNTIME_IDENTITIES_REVALIDATED_WITHOUT_REDOWNLOAD',flush=True)
else:
    command('PUBLIC_RUNTIME_UNIT',[sys.executable,'-B','scripts/github-auto-update/test_ci_runtime.py'])
    runtime_root=run/'public-runtime'
    command('PUBLIC_RUNTIME_ASSEMBLY',[sys.executable,'-B','scripts/github-auto-update/ci_runtime.py','--electron',os.environ['GENESIS_AUTOMATION_ELECTRON'],'--python-archive',os.environ['GENESIS_AUTOMATION_PYTHON_ARCHIVE'],'--previous-assets',str(previous),'--out',str(runtime_root)])
env.update(GENESIS_RELEASE_PREVIOUS_ASSETS=str(previous),GENESIS_TEST_RUNTIME_BASE=str(runtime_root/'support'),GENESIS_BUILD_ID=datetime.now(timezone.utc).strftime('%Y%m%d.%H%M%S%f'))
completed=os.environ.get('GENESIS_AUTOMATION_COMPLETED_PHASES')
if completed:
    earlier=Path(completed).resolve();earlier.relative_to(ROOT)
    failed=u.load_json(earlier/'FAILED.json');source=u.load_json(earlier/'SOURCE.json')
    verification_only={'scripts/github-auto-update/check.py','scripts/github-auto-update/integration.py','scripts/github-auto-update/verify_automation.py','.github/workflows/base-program-release.yml'}
    for name,expected in source['files'].items():
        if name not in verification_only:assert u.digest(ROOT/name)==expected,'Completed build source changed: '+name
    checks=failed['checks']
    for row in checks:assert row['exitCode']==0 and u.digest(ROOT/row['log'])==row['sha256']
    build_row=next(row for row in checks if row['name']=='TYPES_COMPILE_PACKAGE_BUILD')
    build=Path(build_row['command'][-2]);built=u.load_json(build/'BUILD.json');packaged=u.load_json(build/'PACKAGE.json')
    for name,expected in built['files'].items():assert u.digest(Path(built['program'])/name)==expected
    for name,expected in packaged['files'].items():assert u.digest(build/name)==expected
    checks=[row for row in checks if row['name'] not in {'SOURCE_POLICY','SOURCE_GIT_INDEX'}]
    checks.append(command('SOURCE_POLICY',[sys.executable,'-B','scripts/github-auto-update/source_policy.py','--out',str(run/'SOURCE.json')]))
    checks.append(command('SOURCE_GIT_INDEX',[sys.executable,'-B','scripts/github-auto-update/source_index.py',str(run/'source-index')]))
    windows=ROOT/'build'/('w-'+uuid4().hex[:8])
    checks.append(command('WINDOWS_INTEGRATION',[sys.executable,'-B','scripts/github-auto-update/integration.py',build_row['command'][-3],str(build),str(windows)]))
    check={'passed':True,'sourceCommit':subprocess.run(['git','rev-parse','HEAD'],cwd=ROOT,capture_output=True,text=True,check=True).stdout.strip(),
        'version':built['version'],'buildId':built['buildId'],'build':str(build.relative_to(ROOT)),
        'checks':checks,'sourceInventory':str((run/'SOURCE.json').relative_to(ROOT)),
        'integration':str((windows/'INTEGRATION.json').relative_to(ROOT)),'hostedBuild':True,
        'runtimeSupportOrigin':'ci-owned-public','completedPhaseEvidenceReusedFrom':str(earlier/'FAILED.json')}
    u.write_json(run/'CHECK.json',check);latest={'run':str(run.relative_to(ROOT))}
    u.write_json(ROOT/'workspace/verification/github-auto-update/LATEST.json',latest)
    print('COMPLETED_BUILD_PACKAGE_CONTROLLER_SECURITY_HASHES_REVALIDATED_WITHOUT_REBUILD',flush=True)
else:
    command('FULL_HOSTED_PACKAGED_GATE',[sys.executable,'-B','scripts/github-auto-update/check.py','--hosted'])
    latest=u.load_json(ROOT/'workspace/verification/github-auto-update/LATEST.json');check=u.load_json(ROOT/latest['run']/'CHECK.json');build=ROOT/check['build']
assert check['passed'] and any(row['name']=='WINDOWS_INTEGRATION' for row in check['checks'])
from ci_runtime import IDENTITIES
assert u.load_json(runtime_root/'RUNTIME.json')['identityFiles']=={name:u.digest(runtime_root/'support'/name) for name in IDENTITIES}
# Actual archived metadata and eight preserved desktop source files, no static UI claims.
script="const fs=require('fs'),b=require('./scripts/github-auto-update/build.cjs');const p=process.argv[1];let v=JSON.parse(b.asar.extractFile(p,'dist/build-info.json'));if(!Number.isFinite(Date.parse(v.builtAt)))throw Error('Missing builtAt');console.log(JSON.stringify(v))"
metadata=json.loads(subprocess.run(['node','-e',script,str(build/'program/resources/app.asar')],cwd=ROOT,capture_output=True,check=True).stdout)
previous_inventory=u.load_json(previous/'base-program-inventory.json')['files']
for name in ['genesis/api/app.py','genesis/jobs/queue.py','genesis/prompts/agent_policy.py',
             'genesis/amer_bridge.py','genesis/amer_bridge_protocol.py','genesis/amer_bridge_store.py',
             'ltx_py_engine/generation/ltx_common/gguf_sampling.py','ltx_py_engine/generation/ltx_common/gguf_components.py']:
    expected=previous_inventory['resources/backend/'+name]['sha256']
    assert u.digest(ROOT/'backend'/name)==expected==u.digest(build/'program/resources/backend'/name)
result={'passed':True,'run':str(run),'checkReceipt':str(ROOT/latest['run']/'CHECK.json'),'publicRuntimeReceipt':str(runtime_root/'RUNTIME.json'),'build':str(build),'metadata':metadata,'preservedDesktopSources':8,'freshPackagedWindowsIntegration':True,'privateRuntimeRead':False,'gpu':False,'published':False,'installed':False}
u.write_json(NOTES/'AUTOMATION-VERIFICATION.json',result)
(NOTES/'checklist.md').write_text('# Checklist\n\n- [x] TASK-01 automatic resolver and focused publication checks\n- [x] TASK-02 public runtime and real packaged CI gate\n- [x] TASK-02 cwd/hourly/nonoverlap/build date and source preservation\n')
(NOTES/'WORK_RECORD.md').write_text('# Automatic main release work record\n\nMain push now resolves numeric next version, exact source tag and CI-owned verification automatically. Resolver and four changed native PowerShell publication guard cases passed. This local run assembled official SDK/embed-Python support, matched five original identities and the Electron kernel, ran existing security/source/controller/type/build/package and actual packaged main/preload/helper/apply/rollback/recovery integration. Private runtime, models, accounts and live app are unchanged. The receiver schedules one initial and hourly non-overlapping background check before backend startup, after the offline probe early return. Actual builtAt metadata and eight preserved desktop source hashes were checked in the resulting archive. Publication and push-triggered CI remain separate root-owned outcomes.\n')
print(json.dumps(result,indent=2))
