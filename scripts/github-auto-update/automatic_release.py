"""Main-push release resolution and exact-source CI evidence binding. Stdlib only."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess

import updater as u

ROOT = Path(__file__).resolve().parents[2]
TAG = re.compile(r'base-v((?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*))-(\d{8}\.\d{1,14})\Z')
SHA = re.compile(r'[0-9a-f]{40}\Z')
REPO = 'repos/' + u.REPOSITORY


def version(value):
    if not isinstance(value, str) or not re.fullmatch(r'(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)', value):
        raise u.UpdateError('Invalid numeric release version')
    return tuple(map(int, value.split('.')))


def public_releases(rows):
    result = []
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get('tag_name'), str) or type(row.get('draft')) is not bool or type(row.get('prerelease')) is not bool:
            raise u.UpdateError('Invalid release listing entry')
        match = TAG.fullmatch(row['tag_name'])
        if match and not row['draft'] and not row['prerelease']:
            if type(row.get('id')) is not int or row['id'] <= 0:
                raise u.UpdateError('Invalid public release ID')
            result.append((version(match[1]), tuple(map(int, match[2].split('.'))), row))
    if not result:
        raise u.UpdateError('A verified previous public base release is required')
    return [row for _, _, row in sorted(result, key=lambda value: value[:2], reverse=True)]


def program_change(name):
    return name.startswith(('backend/', 'desktop/', 'frontend/', 'scripts/', 'notices/', 'THIRD_PARTY_NOTICES/', 'build-resources/')) or name in {
        '.github/workflows/base-program-release.yml', 'package.json', 'pnpm-lock.yaml', 'tsconfig.json',
        'tsconfig.desktop.json', 'vite.config.ts', 'electron-builder.yml', 'index.html', 'THIRD_PARTY_NOTICES.md'}


def resolve(source, main, package_version, releases, source_for_tag, changes_since, now):
    if not SHA.fullmatch(source) or not SHA.fullmatch(main):
        raise u.UpdateError('Invalid immutable source SHA')
    if source != main:
        return {'release': False, 'reason': 'superseded-main', 'sourceSha': source}
    published = public_releases(releases)
    bindings = {row['tag_name']: source_for_tag(row['tag_name']) for row in published}
    if any(value == source for value in bindings.values()):
        return {'release': False, 'reason': 'source-already-published', 'sourceSha': source}
    latest = published[0]
    changed = changes_since(bindings[latest['tag_name']])
    if not any(program_change(name) for name in changed):
        return {'release': False, 'reason': 'no-program-change', 'sourceSha': source}
    previous = TAG.fullmatch(latest['tag_name'])
    old = version(previous[1]); requested = version(package_version)
    selected = requested if requested > old else (old[0], old[1], old[2] + 1)
    release_version = '.'.join(map(str, selected))
    build_id = now.astimezone(timezone.utc).strftime('%Y%m%d.%H%M%S%f')
    release_tag = 'base-v' + release_version + '-' + build_id
    if any(row['tag_name'] == release_tag for row in releases):
        raise u.UpdateError('Release identity already exists; never overwrite or resume a draft')
    return {'release': True, 'sourceSha': source, 'sourceVersion': package_version, 'version': release_version,
            'buildId': build_id, 'builtAt': now.astimezone(timezone.utc).isoformat(), 'releaseTag': release_tag,
            'previousTag': latest['tag_name'], 'previousReleaseId': latest['id'],
            'previousSourceSha': bindings[latest['tag_name']], 'changedPaths': changed}


class GitHub:
    def api(self, endpoint, *args):
        result = subprocess.run(['gh', 'api', *args, endpoint], cwd=ROOT, capture_output=True,
            timeout=90, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        if result.returncode:
            raise u.UpdateError('GitHub release API request failed')
        return u.parse_json(result.stdout)

    def releases(self):
        pages = self.api(REPO + '/releases?per_page=100', '--paginate', '--slurp')
        if not isinstance(pages, list) or not pages or any(not isinstance(page, list) for page in pages):
            raise u.UpdateError('Invalid paginated release listing')
        return [row for page in pages for row in page]

    def main(self):
        value = self.api(REPO + '/branches/main')['commit']['sha']
        if not isinstance(value, str) or not SHA.fullmatch(value):
            raise u.UpdateError('Invalid main branch source')
        return value

    def tag_source(self, tag):
        obj = self.api(REPO + '/git/ref/tags/' + tag)['object']
        for _ in range(5):
            if obj.get('type') == 'commit' and SHA.fullmatch(obj.get('sha', '')):
                return obj['sha']
            if obj.get('type') != 'tag' or not SHA.fullmatch(obj.get('sha', '')):
                break
            obj = self.api(REPO + '/git/tags/' + obj['sha'])['object']
        raise u.UpdateError('Release tag does not bind an immutable commit')


def git(*args):
    result = subprocess.run(['git', *args], cwd=ROOT, capture_output=True, check=True)
    return result.stdout.decode('utf-8').strip()


def emit(name, value):
    destination = os.environ.get('GITHUB_OUTPUT')
    if destination:
        with Path(destination).open('a', encoding='utf-8') as output:
            output.write(name + '=' + str(value) + '\n')


def assert_ci_evidence(plan, receipt_path):
    receipt = u.load_json(receipt_path)
    if not receipt.get('passed') or receipt.get('sourceCommit') != plan['sourceSha'] or receipt.get('version') != plan['version'] or receipt.get('buildId') != plan['buildId']:
        raise u.UpdateError('CI verification does not bind this exact source/release')
    checks = receipt.get('checks', [])
    if not any(row.get('name') == 'WINDOWS_INTEGRATION' for row in checks):
        raise u.UpdateError('Actual packaged Windows integration is mandatory')
    for row in checks:
        if row.get('exitCode') != 0 or u.digest(ROOT/row['log']) != row['sha256']:
            raise u.UpdateError('CI verification log changed')
    integration = u.load_json(ROOT/receipt['integration'])
    if not integration.get('passed') or not integration.get('samePackagedMainAndProductionPreload') or not integration.get('actualWindowsRollbackHashMatched'):
        raise u.UpdateError('Packaged Windows integration result missing')
    source = u.load_json(ROOT/receipt['sourceInventory'])
    for name, expected in source['files'].items():
        if u.digest(ROOT/name) != expected:
            raise u.UpdateError('Verified source changed before publication')
    build = ROOT/receipt['build']; package = u.load_json(build/'PACKAGE.json')
    if not package.get('passed') or package['version'] != plan['version'] or package['buildId'] != plan['buildId']:
        raise u.UpdateError('CI package identity differs')
    for name, expected in package['files'].items():
        if u.digest(build/name) != expected:
            raise u.UpdateError('Verified release asset changed')
    return u.digest(receipt_path)


def guard(plan, github, receipt):
    if git('rev-parse', 'HEAD') != plan['sourceSha']:
        raise u.UpdateError('Checked-out source changed')
    if github.main() != plan['sourceSha']:
        return False
    releases = github.releases(); published = public_releases(releases)
    if any(github.tag_source(row['tag_name']) == plan['sourceSha'] for row in published):
        return False
    if published[0]['tag_name'] != plan['previousTag']:
        raise u.UpdateError('Published baseline advanced; resolve a new release')
    if any(row['tag_name'] == plan['releaseTag'] for row in releases):
        raise u.UpdateError('Planned release or draft already exists')
    evidence = assert_ci_evidence(plan, receipt)
    refs = github.api(REPO + '/git/matching-refs/tags/' + plan['releaseTag'])
    if not isinstance(refs, list) or refs:
        raise u.UpdateError('Planned tag already exists')
    value = github.api(REPO + '/git/refs', '--method', 'POST', '-f', 'ref=refs/tags/' + plan['releaseTag'], '-f', 'sha=' + plan['sourceSha'])
    if value.get('ref') != 'refs/tags/' + plan['releaseTag'] or value.get('object', {}).get('sha') != plan['sourceSha'] or github.tag_source(plan['releaseTag']) != plan['sourceSha']:
        raise u.UpdateError('Created tag/source binding differs')
    emit('verification_sha256', evidence)
    return True


def main():
    p = argparse.ArgumentParser(); p.add_argument('mode', choices=['resolve', 'guard']); p.add_argument('--plan', required=True); a = p.parse_args()
    github = GitHub(); path = Path(a.plan)
    if a.mode == 'resolve':
        source = os.environ['GITHUB_SHA']
        if git('rev-parse', 'HEAD') != source:
            raise u.UpdateError('Workflow checkout differs from event SHA')
        main_sha = github.main()
        plan = resolve(source, main_sha, u.load_json(ROOT/'package.json')['version'],
            github.releases() if source == main_sha else [], github.tag_source,
            lambda old: git('diff', '--name-only', old, source).splitlines(), datetime.now(timezone.utc))
        u.write_json(path, plan); emit('release', str(plan['release']).lower())
        if plan['release']:
            package = ROOT/'package.json'; raw = package.read_text(encoding='utf-8')
            package.write_text(raw.replace('"version": "' + plan['sourceVersion'] + '"', '"version": "' + plan['version'] + '"', 1), encoding='utf-8')
            if u.load_json(package)['version'] != plan['version']:
                raise u.UpdateError('CI workspace version stamp failed')
            values = {'RELEASE_TAG':plan['releaseTag'], 'PREVIOUS_TAG':plan['previousTag'],
                      'GENESIS_BUILD_ID':plan['buildId'], 'GENESIS_RELEASE_SOURCE_SHA':source,
                      'GENESIS_BUILD_TIME':plan['builtAt'],
                      'GENESIS_RELEASE_PREVIOUS_ASSETS':str(ROOT/'build/previous-assets'),
                      'GENESIS_TEST_RUNTIME_BASE':str(ROOT/'build/ci-public-runtime/support')}
            with Path(os.environ['GITHUB_ENV']).open('a', encoding='utf-8') as env:
                env.write(''.join(name + '=' + value + '\n' for name, value in values.items()))
    else:
        latest = u.load_json(ROOT/'workspace/verification/github-auto-update/LATEST.json')
        publish = guard(u.load_json(path), github, ROOT/latest['run']/'CHECK.json')
        emit('publish', str(publish).lower())
    print('AUTOMATIC_RELEASE_' + a.mode.upper() + '_PASS')


if __name__ == '__main__':
    main()
