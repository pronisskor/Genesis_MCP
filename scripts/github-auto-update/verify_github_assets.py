"""Compare downloaded assets to authenticated GitHub API digests, no URL logging."""
from pathlib import Path
import argparse
import updater as u


def verify(folder,track='base',expected_tag=None):
    track=u.release_track(track);release=u.load_json(folder/'github-release.json')
    if release.get('draft') or release.get('prerelease'):raise u.UpdateError('Unsupported previous release')
    for name in [track+'-update.json',track+'-program-inventory.json']:
        matches=[a for a in release['assets'] if a['name']==name]
        if len(matches)!=1 or u.digest(folder/name)!=u.asset_digest(matches[0]):raise u.UpdateError('Previous metadata asset digest mismatch')
    d=u.validate_descriptor(u.load_json(folder/(track+'-update.json')),track)
    tag=track+'-v'+d['version']+'-'+d['buildId']
    if release.get('tag_name')!=tag or expected_tag is not None and tag!=expected_tag:raise u.UpdateError('Previous release track/tag mismatch')
    matches=[a for a in release['assets'] if a['name']==d['package']['name']]
    if len(matches)!=1 or u.digest(folder/d['package']['name'])!=u.asset_digest(matches[0]):raise u.UpdateError('Previous program asset digest mismatch')
    return d


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('folder');p.add_argument('--track',choices=sorted(u.TRACKS),default='base');p.add_argument('--tag')
    a=p.parse_args();verify(Path(a.folder),a.track,a.tag);print('PREVIOUS_GITHUB_ASSET_DIGESTS_VERIFIED')
