"""Publish the reviewed Genesis MCP assets to the dedicated public repository."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import subprocess
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[3]
REPOSITORY = 'pronisskor/Genesis_MCP'
API = 'https://api.github.com'
REPO_API = '/repos/' + REPOSITORY
COMPONENT_TAG = 'components-0.1.0'


def digest(file):
    with file.open('rb') as handle:
        return hashlib.file_digest(handle, 'sha256').hexdigest()


def credential():
    selected = os.environ.get('GH_TOKEN') or os.environ.get('GITHUB_TOKEN')
    if selected:
        return selected
    output = subprocess.run(
        ['git', '-c', 'credential.interactive=false', 'credential', 'fill'],
        input='protocol=https\nhost=github.com\nusername=pronisskor\npath=Genesis_MCP.git\n\n',
        text=True, capture_output=True, timeout=20,
        env={**os.environ, 'GIT_TERMINAL_PROMPT': '0', 'GCM_INTERACTIVE': 'Never'},
    )
    return next((line[9:] for line in output.stdout.splitlines() if line.startswith('password=')), None)


def api(method, route, token=None, body=None):
    headers = {'Accept': 'application/vnd.github+json', 'User-Agent': 'Genesis-MCP-release', 'Cache-Control': 'no-cache',
               'Content-Type': 'application/json', 'X-GitHub-Api-Version': '2022-11-28'}
    if token:
        headers['Authorization'] = 'Bearer ' + token
    data = json.dumps(body).encode('utf-8') if body is not None else None
    with urlopen(Request(API + route, data, headers, method=method), timeout=30) as response:
        return json.load(response)


def public_repo(token, *, create=False):
    try:
        repo = api('GET', REPO_API, token)
    except HTTPError as error:
        if error.code != 404 or not create:
            raise
        assert api('GET', '/user', token)['login'].casefold() == 'pronisskor'
        repo = api('POST', '/user/repos', token, {'name': 'Genesis_MCP', 'private': False,
                   'auto_init': True, 'description': 'Genesis MCP for Windows'})
    assert repo['full_name'].casefold() == REPOSITORY.casefold()
    assert not repo['private'] and repo['default_branch'] == 'main'
    assert not api('GET', REPO_API)['private'], 'Anonymous repository access is required'


def upload(release, file, token, sha):
    present = next((asset for asset in release['assets'] if asset['name'] == file.name), None)
    if present is None:
        connection = http.client.HTTPSConnection('uploads.github.com', timeout=180)
        try:
            route = f"{REPO_API}/releases/{release['id']}/assets?name={quote(file.name)}"
            with file.open('rb') as stream:
                connection.request('POST', route, stream, headers={
                    'Authorization': 'Bearer ' + token, 'User-Agent': 'Genesis-MCP-release',
                    'Content-Type': 'application/octet-stream', 'Content-Length': str(file.stat().st_size),
                })
                response = connection.getresponse()
                assert response.status == 201, f'{file.name}: upload HTTP {response.status}'
                present = json.load(response)
        finally:
            connection.close()
    assert present['state'] == 'uploaded' and present['size'] == file.stat().st_size
    assert present['digest'] == 'sha256:' + sha, file.name
    print('ASSET_VERIFIED', file.name, present['size'], flush=True)


def anonymous_asset(asset):
    request = Request(asset['browser_download_url'], method='GET', headers={
        'Range': 'bytes=0-0', 'User-Agent': 'Genesis-MCP-public-asset-check',
    })
    for attempt in range(3):
        try:
            with urlopen(request, timeout=40) as response:
                if response.status == 206:
                    assert response.headers.get('Content-Range') == f"bytes 0-0/{asset['size']}"
                else:
                    assert response.status == 200 and int(response.headers['Content-Length']) == asset['size']
                assert len(response.read(1)) == 1
            return
        except HTTPError as error:
            if attempt == 2 or not (error.code in {404, 408, 429} or 500 <= error.code < 600):
                raise
        except (URLError, TimeoutError):
            if attempt == 2:
                raise
        time.sleep(2 * (attempt + 1))


def program_release_notes(body, tag):
    section = re.search(r'^## MCP 사용 변경[ \t]*\n(.*?)(?=^#{1,2}[ \t]|\Z)', body, re.MULTILINE | re.DOTALL)
    if not section or not section[1].strip():
        raise ValueError('RELEASE_NOTES.md에 비어 있지 않은 "## MCP 사용 변경" 항목을 작성하세요. RELEASING.md를 확인하세요.')
    guide = f'https://github.com/{REPOSITORY}/blob/{tag}/docs/mcp/client-setup.md'
    return body.rstrip() + f'\n\n[이 버전의 MCP 사용 안내]({guide})\n'


def publish(token, tag, commit, title, body, files, *, component=False):
    expected = {file.name: (file, digest(file)) for file in files}
    releases = api('GET', REPO_API + '/releases?per_page=100', token)
    release = next((item for item in releases if item['tag_name'] == tag), None)
    if not component and (release is None or release['draft']):
        body = program_release_notes(body, tag)
    if release is None:
        release = api('POST', REPO_API + '/releases', token, {
            'tag_name': tag, 'target_commitish': commit, 'name': title, 'body': body,
            'draft': True, 'prerelease': component,
        })
    assert release['target_commitish'] == commit or (component and not release['draft'])
    for asset in release['assets']:
        if asset['name'] in expected:
            _, sha = expected[asset['name']]
            assert asset['digest'] == 'sha256:' + sha, f"Existing release asset differs: {asset['name']}"
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(upload, release, file, token, sha) for file, sha in expected.values()]
        for future in futures:
            future.result()
    route = REPO_API + '/releases/' + str(release['id'])
    if release['draft']:
        changes = {'draft': False, 'make_latest': 'false' if component else 'true'}
        if not component:
            changes['body'] = body
        release = api('PATCH', route, token, changes)
    public = api('GET', REPO_API + '/releases/tags/' + tag)
    assert not public['draft'] and public['prerelease'] == component
    assets = {a['name']: a for a in public['assets']}
    for name, (_, sha) in expected.items():
        assert assets[name]['digest'] == 'sha256:' + sha, name
    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(anonymous_asset, (assets[name] for name in expected)))
    print('PUBLIC_RELEASE_VERIFIED', public['html_url'], flush=True)
    return {'tag': tag, 'url': public['html_url'], 'id': public['id'], 'assets': {name: sha for name, (_, sha) in expected.items()}}


def publish_components(token, output):
    catalog = json.loads((ROOT / 'scripts/mcp/distribution/catalog.json').read_bytes())
    prefix = f'https://github.com/{REPOSITORY}/releases/download/{COMPONENT_TAG}/'
    rows = [item for item in catalog['components'] if item['url'].startswith(prefix)]
    assert rows and all(item['published'] or item in rows for item in catalog['components'])
    files = []
    for item in rows:
        filename = item['url'].removeprefix(prefix)
        assert Path(filename).name == filename and filename.endswith('.zip')
        file = ROOT / 'build/mcp-components' / filename
        assert file.stat().st_size == item['bytes'] and digest(file) == item['sha256'], filename
        files.append(file)
    sums = output / 'component-SHA256SUMS.txt'
    sums.write_text(''.join(f'{item["sha256"]}  {file.name}\n' for item, file in zip(rows, files)), encoding='utf-8')
    public_repo(token, create=True)
    commit = api('GET', REPO_API + '/git/ref/heads/main', token)['object']['sha']
    body = ('Genesis MCP가 기능을 선택할 때 받는 구성 파일입니다. 각 파일의 SHA256을 확인합니다.\n\n'
            '구성 파일의 기존 라이선스와 고지를 포함했습니다. '
            '[Python](https://www.python.org/), [ComfyUI](https://github.com/Comfy-Org/ComfyUI), '
            '[HyperFrames](https://github.com/heygen-com/hyperframes), [FFmpeg](https://ffmpeg.org/download.html).')
    return publish(token, COMPONENT_TAG, commit, 'Genesis MCP 선택 설치 구성', body, [*files, sums], component=True)


def verify_latest(release_id):
    for attempt in range(5):
        if api('GET', REPO_API + '/releases/latest')['id'] == release_id:
            return
        if attempt < 4:
            time.sleep(2 ** attempt)
    raise RuntimeError('Published release has not appeared in the latest update feed')


def publish_program(token, output, commit, *, include_setup=True):
    public_repo(token)
    build = json.loads((output / 'BUILD.json').read_bytes())
    version = build['version']
    packaged = Path(build['program']).resolve()
    assert packaged.is_relative_to(output)
    identity = json.loads((packaged / 'resources/update-release.json').read_bytes())
    assert identity['product'] == 'com.genesis.mcp' and identity['repository'] == REPOSITORY
    assert identity['version'] == version and identity['buildId'] == build['buildId']
    enabled = identity.get('automatic_updates') or (identity.get('updates_enabled') and identity.get('update_policy') == 'manual')
    assert identity['track'] == 'mcp' and enabled and not identity.get('validation_only')
    assert api('GET', REPO_API + '/git/ref/heads/main', token)['object']['sha'] == commit
    tag = 'v' + version
    archive = Path(build['zip']).resolve()
    assert archive.parent == output and archive.name == f'Genesis-MCP-{version}-program.zip'
    assert archive.stat().st_size == build['program_bytes'] and digest(archive) == build['program_sha256']
    files = [archive]
    sums = output / 'autoupdate' / 'SHA256SUMS.txt'
    if include_setup:
        setup = Path(build['setup']).resolve()
        assert setup.parent == output and digest(setup) == build['setup_sha256']
        files.insert(0, setup)
        sums = output / 'SHA256SUMS.txt'
    descriptor = output / 'mcp-program-update.json'
    descriptor.write_text(json.dumps({'schema_version': 1, 'product': 'com.genesis.mcp',
        'repository': REPOSITORY, 'track': 'mcp', 'version': version,
        'payload': {'url': f'https://github.com/{REPOSITORY}/releases/download/{tag}/{archive.name}',
                    'bytes': archive.stat().st_size, 'sha256': build['program_sha256']}}, indent=2),
        encoding='utf-8', newline=None if include_setup else '\n')
    files.append(descriptor)
    sums.parent.mkdir(exist_ok=True)
    sums.write_text(''.join(f'{digest(file)}  {file.name}\n' for file in files), encoding='utf-8')
    notes = (output / 'RELEASE_NOTES.md').read_text(encoding='utf-8-sig')
    if not include_setup:
        notes += '\n\n앱 정보에서 업데이트 확인 후 업데이트를 클릭하면 다운로드하고 적용합니다.\n'
    proof = publish(token, tag, commit, 'Genesis MCP ' + version, notes, [*files, sums])
    verify_latest(proof['id'])
    assert api('GET', REPO_API + '/git/ref/tags/' + tag)['object']['sha'] == commit
    return {**proof, 'version': version, 'buildId': build['buildId'], 'source_commit': commit}


def main():
    parser = argparse.ArgumentParser(description='Publish verified Genesis MCP releases. See RELEASING.md.')
    parser.add_argument('mode', choices=['check-auth', 'update', 'program', 'components'],
                        help='check-auth probes credentials, update publishes automatic updates, '
                             'program also publishes Setup.exe, components publishes optional runtime assets')
    parser.add_argument('--output', type=Path, help='The existing package directory under build')
    parser.add_argument('--commit', help='Release source commit already on GitHub main')
    arguments = parser.parse_args()
    if arguments.mode != 'check-auth' and arguments.output is None:
        parser.error('--output is required for publishing')
    if arguments.mode in {'update', 'program'} and not arguments.commit:
        parser.error('--commit is required for program releases')
    token = credential()
    if not token:
        parser.exit(1, 'GitHub release authentication unavailable. See RELEASING.md.\n')
    if arguments.mode == 'check-auth':
        public_repo(token)
        print('RELEASE_AUTH_OK', REPOSITORY, flush=True)
        return
    output = arguments.output.resolve()
    assert output.is_relative_to(ROOT / 'build'), 'Release artifacts must stay in the build directory'
    output.mkdir(parents=True, exist_ok=True)
    if arguments.mode == 'components':
        proof = publish_components(token, output)
    else:
        proof = publish_program(token, output, arguments.commit, include_setup=arguments.mode == 'program')
    (output / 'PUBLIC.json').write_text(json.dumps(proof, indent=2), encoding='utf-8')


if __name__ == '__main__':
    try:
        main()
    except HTTPError as error:
        print('GITHUB_HTTP_ERROR', error.code, flush=True)
        raise SystemExit(1)
    except ValueError as error:
        raise SystemExit(str(error)) from None
