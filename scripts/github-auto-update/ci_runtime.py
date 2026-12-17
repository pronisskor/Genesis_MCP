"""Build a disposable public SDK/stdlib support tree, never a private runtime."""
import argparse
import json
from pathlib import Path
import shutil
import stat
import struct
from urllib.request import urlopen
import zipfile

import updater as u
from prepare_previous import prepare

PYTHON_URL = 'https://www.python.org/ftp/python/3.13.12/python-3.13.12-embed-amd64.zip'
PYTHON_SHA256 = '76f238f606250c87c6beac75dccd35ee99070a13490555936abb6cb64ecce3d0'
IDENTITIES = ['version', 'resources/default_app.asar', 'resources/runtime/python.exe',
              'resources/runtime/python313.dll', 'resources/runtime/python313.zip']


def extract_python(archive, destination):
    if u.digest(archive) != PYTHON_SHA256:
        raise u.UpdateError('Official Python archive digest mismatch')
    with zipfile.ZipFile(archive) as source:
        rows = source.infolist()
        if len(rows) > 2000 or sum(row.file_size for row in rows) > 100 * 1024 * 1024:
            raise u.UpdateError('Public Python archive bounds exceeded')
        for row in rows:
            u.safe_name(row.filename)
            if '/' in row.filename or stat.S_ISLNK(row.external_attr >> 16):
                raise u.UpdateError('Unexpected public Python archive path')
        destination.mkdir(parents=True)
        for row in rows:
            with source.open(row) as incoming, (destination/row.filename).open('xb') as output:
                shutil.copyfileobj(incoming, output)
    settings = (destination/'python313._pth').read_text(encoding='utf-8')
    if any(line.strip().startswith('import ') for line in settings.splitlines()):
        raise u.UpdateError('Public test Python must not enable site-packages')


def kernel_sections(file):
    data = Path(file).read_bytes(); pe = struct.unpack_from('<I', data, 0x3c)[0]
    if data[pe:pe+4] != b'PE\0\0': raise u.UpdateError('Expected official Windows PE')
    count = struct.unpack_from('<H', data, pe+6)[0]
    table = pe+24+struct.unpack_from('<H', data, pe+20)[0]
    import hashlib
    result = {}
    for index in range(count):
        row = table+40*index; name = data[row:row+8].split(b'\0')[0].decode('ascii')
        size, offset = struct.unpack_from('<II', data, row+16)
        if name != '.rsrc': result[name] = hashlib.sha256(data[offset:offset+size]).hexdigest()
    return result


def assemble(electron, python_archive, base, manifest, out):
    support = out/'support'
    if support.exists(): raise u.UpdateError('Fresh public runtime support root required')
    if (electron/'version').read_text().strip().lstrip('v') != '41.0.2':
        raise u.UpdateError('Public Electron SDK version mismatch')
    if kernel_sections(electron/'electron.exe') != kernel_sections(base/'Genesis.exe'):
        raise u.UpdateError('Previous program kernel differs from official Electron SDK')
    support.mkdir(parents=True)
    for file in electron.iterdir():
        if file.is_symlink(): raise u.UpdateError('SDK source links forbidden')
        if file.is_file() and (file.suffix in {'.dll','.pak','.bin'} or file.name in {'version','icudtl.dat','LICENSE','LICENSES.chromium.html','vk_swiftshader_icd.json'}):
            shutil.copyfile(file,support/file.name)
    shutil.copytree(electron/'locales',support/'locales')
    (support/'resources').mkdir()
    shutil.copyfile(electron/'resources/default_app.asar',support/'resources/default_app.asar')
    for name in ['Genesis.exe','resources/app.asar']:
        shutil.copyfile(base/name,support/name)
    extract_python(python_archive,support/'resources/runtime')
    identities = {name:u.digest(support/name) for name in IDENTITIES}
    if identities != manifest['identityFiles']:
        raise u.UpdateError('Public runtime does not match all five previous release identities')
    receipt = {'passed':True,'origin':'official-public-electron-sdk-and-python-embeddable',
               'electron':'41.0.2','python':'3.13.12','pythonArchiveSha256':PYTHON_SHA256,
               'identityFiles':identities,'kernelSectionsMatched':len(kernel_sections(electron/'electron.exe')),
               'privateRuntimeRead':False,'sitePackagesIncluded':False,'modelsIncluded':False,'support':str(support)}
    u.write_json(out/'RUNTIME.json',receipt)
    return support


def main():
    p=argparse.ArgumentParser();p.add_argument('--electron',required=True);p.add_argument('--previous-assets',required=True);p.add_argument('--out',required=True);p.add_argument('--python-archive')
    p.add_argument('--track',choices=sorted(u.TRACKS),default='base');a=p.parse_args()
    out=Path(a.out).resolve();out.mkdir(parents=True,exist_ok=True)
    archive=Path(a.python_archive) if a.python_archive else out/'python-3.13.12-embed-amd64.zip'
    if not a.python_archive:
        with urlopen(PYTHON_URL,timeout=60) as incoming,archive.open('xb') as output:
            count=0
            while chunk:=incoming.read(1024*1024):
                count+=len(chunk)
                if count>32*1024*1024:raise u.UpdateError('Official Python download exceeds bound')
                output.write(chunk)
    base=prepare(Path(a.previous_assets),out/'previous-program',a.track)
    assemble(Path(a.electron),archive,base,u.load_json(out/'previous-program/manifest.json'),out)
    print('FIVE_PUBLIC_RUNTIME_IDENTITIES_AND_ELECTRON_KERNEL_VERIFIED')


if __name__=='__main__':main()
