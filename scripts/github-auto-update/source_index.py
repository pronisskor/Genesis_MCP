"""Verify a real isolated Git index; never initialize/change project Git metadata."""
import os
from pathlib import Path
import subprocess
import sys
import source_policy as policy
import updater as u

ROOT=policy.ROOT
out=Path(sys.argv[1]).absolute();out.mkdir(parents=True,exist_ok=False)
gitdir=out/'index.git'
environment={**os.environ,'GIT_CONFIG_NOSYSTEM':'1','GIT_CONFIG_GLOBAL':os.devnull,'GIT_TERMINAL_PROMPT':'0'}


def git(args):
    return subprocess.run(['git','-c','core.longpaths=true',*args],cwd=ROOT,env=environment,capture_output=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))


r=git(['init','--bare',str(gitdir)])
if r.returncode:raise AssertionError('Isolated Git index init failed: '+r.stderr.decode(errors='replace')[:1500])
prefix=['--git-dir='+str(gitdir),'--work-tree='+str(ROOT)]
names=sorted(policy.validate(policy.files()))
pathspec=out/'paths.nul';pathspec.write_bytes(b'\0'.join(name.encode() for name in names)+b'\0')
r=git([*prefix,'add','--pathspec-from-file='+str(pathspec),'--pathspec-file-nul'])
if r.returncode:raise AssertionError('Source allowlist and .gitignore disagree: '+r.stderr.decode(errors='replace')[:1500])
tracked=git([*prefix,'ls-files','-z']).stdout.decode().strip('\0').split('\0')
policy.validate(tracked)
required=['backend/genesis/image/resources/z-image-turbo/tokenizer/'+name for name in ['tokenizer.json','tokenizer_config.json','merges.txt','vocab.json']]
assert all(name in tracked for name in required),'Required tokenizer resources absent from actual Git index'
assert any(name.startswith('scripts/base-incremental-update/') for name in tracked),'Necessary existing tooling omitted'
assert not any(name.startswith(('workspace/','build/','video-addons/','node_modules/')) or Path(name).name in {'auth.json','credentials.json','installation.json','startup.json'} for name in tracked)
for name in ['workspace/auth.json','workspace/projects/result.png','backend/genesis/resources/credentials.json']:
    assert git([*prefix,'check-ignore','--no-index',name]).returncode==0,'Sensitive path not ignored'
u.write_json(out/'INDEX.json',{'passed':True,'files':{name:u.digest(ROOT/name) for name in tracked},'requiredTokenizerResources':required,
    'credentialsOrWorkspaceTracked':False,'projectGitMetadataChanged':False})
print('ACTUAL_ISOLATED_GIT_INDEX_TOKENIZERS_AND_EXISTING_TOOLS_PASS',len(tracked))
