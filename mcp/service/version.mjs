import fs from 'node:fs';
import path from 'node:path';
import {unlinked,PRODUCT} from './layout.mjs';

/** Report the running installation, never a stale adapter or SDK literal. */
export function appVersion(configuration){
 const file=configuration.packaged
  ?path.join(configuration.resourcesRoot||path.join(configuration.installationRoot,'resources'),'update-release.json')
  :path.join(configuration.installationRoot,'package.json');
 const value=JSON.parse(fs.readFileSync(unlinked(file),'utf8').replace(/^\uFEFF/,''));
 if(configuration.packaged&&value.product!==PRODUCT.id)throw Error('INVALID_RELEASE_IDENTITY');
 if(typeof value.version!=='string'||!/^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$/.test(value.version))throw Error('INVALID_RELEASE_VERSION');
 return value.version;
}
