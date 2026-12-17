"""Reconstruct only the previous program payload from verified release assets."""
import argparse
from pathlib import Path
import updater as u


def prepare(assets,destination,track='base'):
    track=u.release_track(track)
    d=u.validate_descriptor(u.load_json(assets/(track+'-update.json')),track)
    inventory_file=assets/(track+'-program-inventory.json')
    if u.digest(inventory_file)!=d.get('inventorySha256'):raise u.UpdateError('Previous inventory digest mismatch')
    inventory=u.load_json(inventory_file)
    m=u.unpack_verified(assets/d['package']['name'],d,destination)
    expected={name:{'sha256':row['sha256'],'size':row['size']} for name,row in m['files'].items()}
    if inventory['files']!=expected or inventory['identityFiles']!=m['identityFiles']:raise u.UpdateError('Previous inventory chain mismatch')
    for key in ['repository','track','version','buildId','runtime']:
        if inventory[key]!=m[key]:raise u.UpdateError('Previous inventory identity mismatch')
    return destination/'payload'


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--assets',required=True);p.add_argument('--out',required=True)
    p.add_argument('--track',choices=sorted(u.TRACKS),default='base');a=p.parse_args()
    print(prepare(Path(a.assets),Path(a.out),a.track))
