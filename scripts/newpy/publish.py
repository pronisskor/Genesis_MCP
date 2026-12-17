"""Publish only this repository's verified artifacts; credentials stay in memory."""
import argparse
import http.client
import json
from pathlib import Path
import sys
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parent))
import updater as u


def request(method, path, token, value=None):
    assert path.startswith(u.API + '/')
    data = json.dumps(value).encode() if value is not None else None
    with urlopen(Request(path, data=data, method=method, headers={
        'Authorization': 'Bearer ' + token, 'Accept': 'application/vnd.github+json',
        'Content-Type': 'application/json', 'User-Agent': 'Genesis_newPY-release',
        'X-GitHub-Api-Version': '2022-11-28'}), timeout=60) as response:
        return json.load(response)


def upload(release, file, token):
    checksum = u.digest(file)
    present = [row for row in release['assets'] if row['name'] == file.name]
    if present:
        assert len(present) == 1 and present[0]['digest'] == 'sha256:' + checksum and present[0]['size'] == file.stat().st_size
        return present[0]
    connection = http.client.HTTPSConnection('uploads.github.com', timeout=600)
    try:
        connection.putrequest('POST', '/repos/' + u.REPOSITORY + '/releases/' + str(release['id']) + '/assets?name=' + quote(file.name))
        connection.putheader('Authorization', 'Bearer ' + token)
        connection.putheader('Accept', 'application/vnd.github+json')
        connection.putheader('User-Agent', 'Genesis_newPY-release')
        connection.putheader('Content-Type', 'application/octet-stream')
        connection.putheader('Content-Length', str(file.stat().st_size))
        connection.endheaders()
        sent = 0
        milestone = 0
        with file.open('rb') as stream:
            while chunk := stream.read(8 * 1024 * 1024):
                connection.send(chunk)
                sent += len(chunk)
                if sent // (256 * 1024 * 1024) > milestone:
                    milestone = sent // (256 * 1024 * 1024)
                    print('NEWPY_UPLOAD_BYTES', file.name, sent, flush=True)
        response = connection.getresponse()
        if response.status != 201:
            raise RuntimeError('Asset upload HTTP ' + str(response.status))
        result = json.loads(response.read())
        assert result['digest'] == 'sha256:' + checksum and result['size'] == file.stat().st_size
        print('NEWPY_ASSET_VERIFIED', file.name, result['size'], checksum, flush=True)
        return result
    finally:
        connection.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('mode', choices=['draft', 'publish'])
    parser.add_argument('--commit', required=True)
    parser.add_argument('--assets', required=True, type=Path)
    parser.add_argument('--body', required=True, type=Path)
    args = parser.parse_args()
    metadata = json.loads((args.assets / 'INSTALLATION.json').read_bytes())
    tag = metadata['track'] + '-v' + metadata['version'] + '-' + metadata['buildId']
    token = u.runtime_token()
    assert token, 'GitHub authentication is required'
    try:
        releases = request('GET', u.API + '/releases?per_page=100', token)
        matching = [row for row in releases if row['tag_name'] == tag]
        if matching:
            assert len(matching) == 1
            release = matching[0]
            assert release['target_commitish'] == args.commit
        else:
            assert args.mode == 'draft'
            release = request('POST', u.API + '/releases', token, {
                'tag_name': tag, 'target_commitish': args.commit, 'draft': True, 'prerelease': False,
                'name': 'Genesis_newPY ' + metadata['version'] + ' · Python 3.13.18',
                'body': args.body.read_text(encoding='utf-8')})
        descriptor = args.assets / (metadata['track'] + '-update.json')
        update = json.loads(descriptor.read_bytes())
        names = [update['package']['name'], descriptor.name, 'INSTALLATION.json', 'Install.ps1',
                 'verification.json', *(part['name'] for part in metadata['parts'])]
        if args.mode == 'draft':
            assert release['draft'], 'Published releases are immutable'
            for name in names:
                file = args.assets / name
                assert file.is_file() and file.stat().st_size < 2 * 1024 ** 3
                upload(release, file, token)
        else:
            for name in names:
                file = args.assets / name
                row = next(item for item in release['assets'] if item['name'] == name)
                assert row['digest'] == 'sha256:' + u.digest(file) and row['size'] == file.stat().st_size
            if release['draft']:
                release = request('PATCH', u.API + '/releases/' + str(release['id']), token,
                                  {'draft': False, 'make_latest': 'true', 'body': args.body.read_text(encoding='utf-8')})
        (args.assets / 'PUBLISHED.json').write_text(json.dumps({'id': release['id'], 'tag': tag,
            'url': release['html_url'], 'draft': release['draft'], 'commit': args.commit}), encoding='utf-8')
        print('NEWPY_RELEASE', json.dumps({'id': release['id'], 'draft': release['draft'], 'url': release['html_url']}), flush=True)
    finally:
        token = None


if __name__ == '__main__':
    try:
        main()
    except HTTPError as error:
        print('NEWPY_RELEASE_HTTP_ERROR', error.code, file=sys.stderr)
        raise SystemExit(1)
