"""Explicit development source publication allowlist. No secret values in output."""
import argparse
import os
from pathlib import Path
import re
import subprocess
import updater as u

ROOT=Path(__file__).resolve().parents[2]
ROOT_FILES={'AGENTS.md','README.md','WORKFLOW.md','WORK_RECORD_FORMAT.md','THIRD_PARTY_NOTICES.md','PRESERVED_BASELINES.json','package.json','pnpm-lock.yaml',
    'tsconfig.json','tsconfig.desktop.json','vite.config.ts','electron-builder.yml','index.html','.gitignore'}
EXTENSIONS={'.py','.ts','.tsx','.js','.cjs','.mjs','.json','.md','.txt','.toml','.lock','.yaml','.yml','.ps1','.svg','.css','.html','.ico','.png','.woff2','.cpp','.h','.hpp','.c','.cu','.cuh'}
ROOTS={'desktop','frontend','backend','notices','THIRD_PARTY_NOTICES','build-resources','tests','addons'}
LICENSE_FILES={'notices/qwen-common-python/comfy-angle/electron-LICENSE',
    'notices/qwen-common-python/pyopengl/gle_COPYING','notices/qwen-common-python/pyopengl/gle_COPYING.src'}


def allowed(name):
    try:u.safe_name(name)
    except u.UpdateError:return False
    p=Path(name)
    if p.parts[0]=='addons' and not (name.startswith('addons/minimax-h3/') and p.suffix in {'.py','.md','.json'}):return False
    if any(part.casefold() in {'node_modules','__pycache__','data','models','workspace','video-addons','.git','.code-edit','.code-edit-plan','cache','logs'} for part in p.parts):return False
    if p.name.casefold() in {'installation.json','startup.json','auth.json','accounts.json','credentials.json','secrets.json'} or p.name.startswith('.env'):return False
    scripts=name.startswith('scripts/') and p.suffix in {'.py','.ps1','.js','.mjs','.cjs','.ts','.sh','.cmd'}
    license_file=p.parts[0] in ROOTS and re.fullmatch(r'(?i)(LICENSE|NOTICE|COPYING)(?:[._-].*)?',p.name)
    newpy_docs=name in {'docs/maintenance/project-switch-release/WORK_RECORD.md','docs/maintenance/project-switch-latency-review/WORK_RECORD.md','docs/maintenance/music-dark-mode/WORK_RECORD.md','docs/maintenance/h3-reference-menu-timeout/WORK_RECORD.md','docs/maintenance/queue-start-incident/WORK_RECORD.md','docs/maintenance/queue-card-release/WORK_RECORD.md','docs/maintenance/result-loading/README.md','docs/maintenance/ace-step-integration/VERIFICATION.md','docs/maintenance/result-loading-release/WORK_RECORD.md','docs/maintenance/newpy-313/installed-baseline.json','docs/maintenance/newpy-313/verification.json','docs/distribution/newpy.md',
        'docs/distribution/RELEASES.md','docs/distribution/releases.json',
        'docs/maintenance/genesis-update-decouple-20261208/WORK_RECORD.md',
        'docs/maintenance/remove-qwen-image-20261211/WORK_RECORD.md',
        'docs/maintenance/video-aspect-ratios-20261211/WORK_RECORD.md',
        'docs/maintenance/standalone-cleanup-20261210/WORK_RECORD.md',
        'docs/maintenance/project-delete-404/WORK_RECORD.md','docs/maintenance/queue-editor-return-20261208/WORK_RECORD.md',
        'docs/maintenance/result-to-queue-20261208/WORK_RECORD.md','scripts/minigene/tts/management-live-entry.tsx'}
    return name in ROOT_FILES or name in LICENSE_FILES or newpy_docs or name in {'scripts/minigene/upstream.json','scripts/minigene/overlay-paths.json','scripts/minigene/requirements-cpu.txt','scripts/minigene/tts/speech-test-entry.tsx','docs/tts.md'} or scripts or bool(license_file) or (p.suffix in EXTENSIONS and (p.parts[0] in ROOTS or name.startswith(('scripts/github-auto-update/','.github/workflows/')))) or name=='docs/distribution/github-auto-update.md'


def files():
    for root in ROOTS|{'scripts','.github/workflows'}:
        folder=ROOT/root
        if not folder.exists():continue
        for current,dirs,names in os.walk(folder,followlinks=False):
            dirs[:]=[d for d in dirs if d not in {'__pycache__','node_modules','models','data'}]
            for name in names:
                file=Path(current)/name;relative=file.relative_to(ROOT).as_posix()
                if allowed(relative):yield relative
    for name in ROOT_FILES|{'scripts/stamp-app-preferences-build.mjs','docs/distribution/github-auto-update.md','docs/tts.md'}:
        if (ROOT/name).is_file():yield name


def validate(names):
    inventory={}
    for name in sorted(set(names)):
        if not allowed(name):raise u.UpdateError('Publication path is outside the source allowlist: '+name)
        f=u.secure_path(ROOT,name)
        if f.stat().st_size>25*1024*1024:raise u.UpdateError('Source file too large: '+name)
        if f.suffix not in {'.ico','.png','.woff2'}:
            data=f.read_bytes()
            if re.search(rb'\b(?:ghp_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|sk-proj-[A-Za-z0-9_-]{30,})\b',data):
                raise u.UpdateError('Credential-shaped material rejected: '+name)
        inventory[name]=u.digest(f)
    return inventory


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--tracked',action='store_true');p.add_argument('--out',required=True);args=p.parse_args()
    if args.tracked:
        result=subprocess.run(['git','ls-files','-z'],cwd=ROOT,capture_output=True,check=True)
        names=result.stdout.decode().strip('\0').split('\0')
    else:names=list(files())
    inventory=validate(names);u.write_json(Path(args.out),{'passed':True,'files':inventory,'trackedGitIndexChecked':args.tracked})
    print('SOURCE_ALLOWLIST_AND_SECRET_PATTERN_GATE_PASS',len(inventory))
