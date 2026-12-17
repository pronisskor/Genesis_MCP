const fs = require('node:fs'), path = require('node:path'), crypto = require('node:crypto');
const { spawnSync } = require('node:child_process');
const { createRequire } = require('node:module');
const assert = require('node:assert/strict');
const ROOT = path.resolve(__dirname, '../..');
const sha = file => crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex');
function library(name, prefix) {
  const pnpm = path.join(ROOT, 'node_modules/.pnpm');
  const folder = fs.readdirSync(pnpm).find(x => x.startsWith(prefix));
  if (!folder) throw Error('Required existing dependency missing: ' + name);
  return path.join(pnpm, folder, 'node_modules', name);
}
const builder = library('app-builder-lib', 'app-builder-lib@26.8.1');
const asar = require(library('@electron/asar', '@electron+asar@3.4.1'));
const pe = createRequire(path.join(builder, 'package.json'))('resedit');
function command(name, args, env) {
  const r = spawnSync(process.execPath, args, {cwd: ROOT, windowsHide: true, stdio: 'inherit', env: {...process.env, ...env}});
  if (r.status !== 0) throw Error(name + ' failed: ' + (r.error?.code || r.status));
}
function replaceIcon(resource, icon) {
  const groups = pe.Resource.IconGroupEntry.fromEntries(resource.entries);
  if (!groups.length) throw Error('Expected application icon resource missing');
  for (const group of groups) pe.Resource.IconGroupEntry.replaceIconsForResource(
    resource.entries, group.id, group.lang, icon.icons.map(frame => frame.data));
}
async function integrity(exe, archive) {
  const computed = await require(path.join(builder, 'out/asar/integrity.js')).computeData({ resourcesPath: path.dirname(archive), resourcesRelativePath: 'resources', resourcesDestinationPath: path.dirname(archive), extraResourceMatchers: [] });
  const entries = pe.NtExecutableResource.from(pe.NtExecutable.from(fs.readFileSync(exe))).entries.filter(x => x.type === 'INTEGRITY' && x.id === 'ELECTRONASAR');
  assert.equal(entries.length, 1);
  assert.deepEqual(JSON.parse(Buffer.from(entries[0].bin).toString()), Object.entries(computed).map(([file, v]) => ({file: path.win32.normalize(file), alg: v.algorithm, value: v.hash})));
  return computed;
}
async function build(base, out, buildId, compile = true, track = process.env.GENESIS_RELEASE_TRACK || 'base') {
  if (!['base','minimax'].includes(track)) throw Error('Unsupported release track');
  if (!/^\d{8}\.\d{1,14}$/.test(buildId)) throw Error('Unique GENESIS_BUILD_ID required');
  if (fs.existsSync(out)) throw Error('Immutable output already exists');
  if (compile) {
    command('renderer typecheck', ['node_modules/typescript/bin/tsc', '--noEmit']);
    command('desktop typecheck', ['node_modules/typescript/bin/tsc', '--noEmit', '-p', 'tsconfig.desktop.json']);
    command('renderer', ['node_modules/vite/bin/vite.js', 'build', '--configLoader', 'native']);
    command('desktop', ['node_modules/typescript/bin/tsc', '-p', 'tsconfig.desktop.json', '--noEmit', 'false']);
    command('preload', ['node_modules/esbuild/bin/esbuild', 'desktop/preload.ts', '--bundle', '--platform=node', '--format=cjs', '--external:electron', '--outfile=build/desktop/preload.cjs']);
  }
  fs.mkdirSync(out, {recursive: true});
  const app = path.join(out, 'app-source'), program = path.join(out, 'program');
  fs.mkdirSync(path.join(app, 'build/desktop'), {recursive: true});
  for (const name of fs.readdirSync(path.join(ROOT, 'build/desktop'))) if (/\.(js|cjs)$/.test(name)) fs.copyFileSync(path.join(ROOT, 'build/desktop', name), path.join(app, 'build/desktop', name));
  fs.cpSync(path.join(ROOT, 'dist'), path.join(app, 'dist'), {recursive: true});
  const pkg = JSON.parse(fs.readFileSync(path.join(ROOT, 'package.json')));
  // Electron's packaged entry, not a test-specific replacement main or preload.
  fs.writeFileSync(path.join(app, 'package.json'), JSON.stringify({name: pkg.name, version: pkg.version, type: 'module', main: pkg.main}));
  const metadata = {version: pkg.version, releaseTrack: track, buildId, electron: '41.0.2',
    builtAt: process.env.GENESIS_BUILD_TIME || new Date().toISOString()};
  if (!Number.isFinite(Date.parse(metadata.builtAt))) throw Error('Valid build time required');
  fs.writeFileSync(path.join(app, 'dist/build-info.json'), JSON.stringify(metadata));
  fs.copyFileSync(path.join(ROOT, 'THIRD_PARTY_NOTICES.md'), path.join(app, 'THIRD_PARTY_NOTICES.md'));
  fs.cpSync(path.join(ROOT, 'THIRD_PARTY_NOTICES'), path.join(app, 'THIRD_PARTY_NOTICES'), {recursive: true});
  fs.mkdirSync(path.join(program, 'resources/updater'), {recursive: true});
  await asar.createPackage(app, path.join(program, 'resources/app.asar'));
  fs.copyFileSync(path.join(base, 'Genesis.exe'), path.join(program, 'Genesis.exe'));
  const executable = pe.NtExecutable.from(fs.readFileSync(path.join(program,'Genesis.exe')));
  const resource = pe.NtExecutableResource.from(executable);
  resource.entries = resource.entries.filter(x => x.type !== 'INTEGRITY');
  const versions = pe.Resource.VersionInfo.fromEntries(resource.entries);
  assert.equal(versions.length,1);
  versions[0].setFileVersion(...pkg.version.split('.').map(Number),0);
  versions[0].setProductVersion(...pkg.version.split('.').map(Number),0);
  versions[0].outputToResourceEntries(resource.entries);
  replaceIcon(resource, pe.Data.IconFile.from(fs.readFileSync(path.join(ROOT,'build-resources/genesis/icon.ico'))));
  resource.outputResource(executable);
  fs.writeFileSync(path.join(program,'Genesis.exe'),Buffer.from(executable.generate()));
  const computed = await require(path.join(builder, 'out/asar/integrity.js')).computeData({resourcesPath: path.join(program, 'resources'), resourcesRelativePath:'resources', resourcesDestinationPath:path.join(program,'resources'), extraResourceMatchers:[]});
  await require(path.join(builder,'out/electron/electronWin.js')).addWinAsarIntegrity(path.join(program,'Genesis.exe'),computed);
  await integrity(path.join(program,'Genesis.exe'),path.join(program,'resources/app.asar'));
  fs.copyFileSync(path.join(ROOT,'scripts/github-auto-update/updater.py'),path.join(program,'resources/updater/updater.py'));
  function backend(directory, relative = '') {
    for (const row of fs.readdirSync(directory, {withFileTypes:true})) {
      if (row.isSymbolicLink()) throw Error('Backend source links are forbidden');
      const name = relative ? relative + '/' + row.name : row.name;
      if (row.isDirectory()) { if (!['__pycache__','models','data'].includes(row.name)) backend(path.join(directory,row.name),name); }
      else if (row.isFile() && (name.endsWith('.py') || name.includes('/resources/') && /\.(json|txt|md)$/.test(name))) {
        const destination = path.join(program,'resources/backend',name);
        fs.mkdirSync(path.dirname(destination),{recursive:true});fs.copyFileSync(path.join(directory,row.name),destination);
      }
    }
  }
  for (const name of ['genesis','ltx_py_engine']) backend(path.join(ROOT,'backend',name),name);
  if (track === 'minimax') {
    // Only the small adapter belongs to the program. Native Comfy, weights,
    // external settings and the selected Python remain in the existing addon.
    const adapter = path.join(ROOT,'addons/minimax-h3');
    const destination = path.join(program,'resources/backend/genesis/video/minimax_h3');
    fs.mkdirSync(destination,{recursive:true});
    for (const row of fs.readdirSync(adapter,{withFileTypes:true})) {
      if (row.isSymbolicLink()) throw Error('H3 adapter links are forbidden');
      if (row.isFile() && row.name.endsWith('.py')) fs.copyFileSync(path.join(adapter,row.name),path.join(destination,row.name));
    }
    fs.cpSync(path.join(adapter,'control_nodes'),path.join(destination,'control_nodes'),{recursive:true,filter:file=>!file.includes('__pycache__')&&!file.endsWith('.pyc')});
  }
  fs.writeFileSync(path.join(program,'resources/update-release.json'),JSON.stringify({...metadata,track,runtime:{electron:'41.0.2',platform:'win32',arch:'x64',pythonAbi:'cp313'},repository:'pronisskor/MiniGene'}));
  const hashes = {};
  for (const name of ['Genesis.exe','resources/app.asar','resources/updater/updater.py','resources/update-release.json']) hashes[name]=sha(path.join(program,name));
  function inventory(directory,relative='resources/backend') {
    for (const row of fs.readdirSync(directory,{withFileTypes:true})) {
      const name=relative+'/'+row.name;
      if (row.isDirectory()) inventory(path.join(directory,row.name),name);
      else hashes[name]=sha(path.join(program,name));
    }
  }
  inventory(path.join(program,'resources/backend'));
  fs.writeFileSync(path.join(out,'BUILD.json'),JSON.stringify({passed:true,base,program,buildId,version:pkg.version,track,files:hashes,exeAsarIntegrityVerified:true,runtimePackaged:false},null,2));
  return out;
}
if (require.main === module) build(path.resolve(process.argv[2]), path.resolve(process.argv[3]), process.argv[4], true, process.argv[5] || process.env.GENESIS_RELEASE_TRACK || 'base').catch(e=>{console.error(e.message);process.exitCode=1});
module.exports={build,integrity,asar,sha,replaceIcon};
