// Build the new runtime profile on top of an explicitly verified MiniGene program SDK.
const fs = require('node:fs'), path = require('node:path'), crypto = require('node:crypto');
const {spawnSync} = require('node:child_process');
const {createRequire} = require('node:module');
const assert = require('node:assert/strict');
const ROOT = path.resolve(__dirname, '../..');
const shared = require('../github-auto-update/build.cjs');
const retirement = require('./remove_qwen.cjs');
const aspectRatios = require('./aspect_ratios.cjs');
const musicUI = require('./music_ui.cjs');
const resultLoading = require('./result_loading.cjs');
const queueStart = require('./queue_start.cjs');
const compactResults = require('./compact_results.cjs');
const referenceActions = require('./reference_actions.cjs');
const resultTransition = require('./result_transition.cjs');
const sha = shared.sha;
const library = (name, prefix) => path.join(ROOT, 'node_modules/.pnpm', fs.readdirSync(path.join(ROOT, 'node_modules/.pnpm')).find(x => x.startsWith(prefix)), 'node_modules', name);
const builder = library('app-builder-lib', 'app-builder-lib@26.8.1');
const pe = createRequire(path.join(builder, 'package.json'))('resedit');

function copyTree(source, destination, filter = () => true, link = false, prefix = '') {
  fs.mkdirSync(destination, {recursive:true});
  for (const row of fs.readdirSync(source, {withFileTypes:true})) {
    const name = prefix + row.name;
    if (!filter(name, row)) continue;
    const from = path.join(source, row.name), to = path.join(destination, row.name);
    if (row.isDirectory()) copyTree(from, to, filter, link, name + '/');
    else if (row.isFile() || row.isSymbolicLink()) {
      if (link && !row.isSymbolicLink()) fs.linkSync(from, to);
      else fs.copyFileSync(from, to);
    }
  }
}

async function stamp(executable, archive, version) {
  const image = pe.NtExecutable.from(fs.readFileSync(executable));
  const resource = pe.NtExecutableResource.from(image);
  resource.entries = resource.entries.filter(row => row.type !== 'INTEGRITY');
  const versions = pe.Resource.VersionInfo.fromEntries(resource.entries);
  assert.equal(versions.length, 1);
  versions[0].setFileVersion(...version.split('.').map(Number), 0);
  versions[0].setProductVersion(...version.split('.').map(Number), 0);
  versions[0].outputToResourceEntries(resource.entries);
  resource.outputResource(image);
  fs.writeFileSync(executable, Buffer.from(image.generate()));
  const computed = await require(path.join(builder, 'out/asar/integrity.js')).computeData({
    resourcesPath:path.dirname(archive), resourcesRelativePath:'resources', resourcesDestinationPath:path.dirname(archive), extraResourceMatchers:[]});
  await require(path.join(builder, 'out/electron/electronWin.js')).addWinAsarIntegrity(executable, computed);
  await shared.integrity(executable, archive);
}

function patchBackendStartup(file) {
  const source = fs.readFileSync(file, 'utf8');
  const baseline = "const startupTimeout = paths.releaseTrack === 'minimax-h3-16gb' ? 300000 : 30000;";
  const current = "const startupTimeout = paths.releaseTrack === 'minimax-h3-16gb' ? 600000 : 30000;";
  assert.equal(source.split(baseline).length + source.split(current).length, 3,
    'Unexpected deployed backend startup preimage');
  if (source.includes(baseline)) fs.writeFileSync(file, source.replace(baseline, current));
}

async function build(base, runtime, output, buildId, link = false) {
  assert(/^\d{8}\.\d{1,14}$/.test(buildId), 'Unique build ID required');
  assert(!fs.existsSync(output), 'Output is immutable; choose a fresh directory');
  const baseline = path.join(base, 'app');
  const installed = JSON.parse(fs.readFileSync(path.join(baseline, 'resources/update-release.json')));
  assert((installed.repository === 'pronisskor/MiniGene' && installed.version === '0.1.41') ||
    (installed.repository === 'pronisskor/Genesis_newPY' && ['0.2.0','0.2.1','0.2.2','0.2.3','0.2.4','0.2.5'].includes(installed.version)),
    'A verified MiniGene 0.1.41 or Genesis_newPY program SDK is required');
  const runtimeInfo = JSON.parse(fs.readFileSync(path.join(runtime, 'generation-runtime.json')));
  assert.equal(runtimeInfo.python_version, '3.13.18');
  assert(runtimeInfo.engine_dependencies.h3 && runtimeInfo.engine_dependencies.tts);
  const compile = spawnSync(process.execPath, ['node_modules/typescript/bin/tsc', '-p', 'tsconfig.desktop.json', '--noEmit', 'false'], {cwd:ROOT, stdio:'inherit', windowsHide:true});
  assert.equal(compile.status, 0);
  const app = path.join(output, 'app'), resources = path.join(app, 'resources');
  fs.mkdirSync(resources, {recursive:true});
  for (const row of fs.readdirSync(baseline, {withFileTypes:true})) {
    if (row.isDirectory() && row.name === 'locales') copyTree(path.join(baseline, row.name), path.join(app, row.name));
    if (row.isFile() && (/\.(dll|exe|pak|bin|dat|html|txt)$/.test(row.name) || ['version','vk_swiftshader_icd.json'].includes(row.name)))
      fs.copyFileSync(path.join(baseline, row.name), path.join(app, row.name));
  }
  fs.copyFileSync(path.join(baseline, 'resources/default_app.asar'), path.join(resources, 'default_app.asar'));
  copyTree(path.join(baseline, 'resources/backend'), path.join(resources, 'backend'), name =>
    !name.includes('__pycache__') && !name.endsWith('.pyc') && name !== 'genesis/runtime/resources/minigene-h3-support.zip' && !name.includes('/minimax_h3/resources/h3-engine-patch.') && retirement.includeBackend(name));
  for (const name of ['runtime/engine_packages.py', ...retirement.overlays]) fs.copyFileSync(path.join(ROOT, 'backend/genesis', name), path.join(resources, 'backend/genesis', name));
  copyTree(path.join(ROOT, 'backend/genesis/tts'), path.join(resources, 'backend/genesis/tts'), name => !name.includes('__pycache__') && !name.endsWith('.pyc'));
  copyTree(path.join(ROOT, 'backend/genesis/music'), path.join(resources, 'backend/genesis/music'), name => !name.includes('__pycache__') && !name.endsWith('.pyc'));
  fs.copyFileSync(path.join(ROOT, 'backend/genesis/api/routes_music.py'), path.join(resources, 'backend/genesis/api/routes_music.py'));
  copyTree(path.join(ROOT, 'addons/minimax-h3'), path.join(resources, 'backend/genesis/video/minimax_h3'), name =>
    !name.includes('__pycache__') && !name.endsWith('.pyc') && !name.startsWith('workflows/') && !name.endsWith('settings.example.json'));
  const support = spawnSync(path.join(runtime,'python.exe'), ['-I','-B','-X','utf8',path.join(ROOT,'scripts/newpy/prepare_h3_support.py'),path.join(baseline,'resources'),resources], {cwd:ROOT,stdio:'inherit',windowsHide:true});
  assert.equal(support.status,0,'H3-only support packaging failed');
  copyTree(runtime, path.join(resources, 'runtime'), () => true, link);
  const coreSource = path.join(base, 'h3-workflow-engine');
  const core = path.join(output, 'h3-workflow-engine');
  copyTree(coreSource, core, name => !name.startsWith('build/runtime') && !name.startsWith('build/runs') &&
    !name.includes('__pycache__') && !name.endsWith('.pyc') && !name.split('/').includes('.git'), link);
  const profile = {schema_version:1, python:'3.13.18', core_identity_sha256:sha(path.join(core, 'h3-core-identity.json')),
    workflow_identity_sha256:sha(path.join(core, 'workflow-engine.json')), ffmpeg_sha256:sha(path.join(core, 'build/ffmpeg/ffmpeg.exe'))};
  fs.writeFileSync(path.join(resources, 'backend/genesis/video/minimax_h3/resources/newpy-profile.json'), JSON.stringify(profile));
  fs.mkdirSync(path.join(resources, 'updater'));
  fs.copyFileSync(path.join(ROOT, 'scripts/newpy/updater.py'), path.join(resources, 'updater/updater.py'));
  const source = path.join(output, 'app-source');
  shared.asar.extractAll(path.join(baseline, 'resources/app.asar'), source);
  // Freshly extracted libraries can take over five minutes to verify on Windows.
  // Keep every verification check; allow it to finish before terminating the backend.
  patchBackendStartup(path.join(source, 'build/desktop/backend-process.js'));
  const retired = retirement.rewriteRenderer(source);
  const ratioMenu = aspectRatios.rewriteRenderer(source);
  const music = await musicUI.prepare(source);
  const resultMediaLoading = await resultLoading.prepare(source);
  const queueStartAdmission = await queueStart.prepare(source);
  const compactResultCards = await compactResults.prepare(source);
  const projectTransition = await resultTransition.prepare(source);
  const h3ReferenceActions = await referenceActions.prepare(source);
  fs.copyFileSync(path.join(ROOT, 'build/desktop/github-updater.js'), path.join(source, 'build/desktop/github-updater.js'));
  fs.copyFileSync(path.join(ROOT, 'build/desktop/minigene-support.js'), path.join(source, 'build/desktop/minigene-support.js'));
  fs.mkdirSync(path.join(source,'support'),{recursive:true});
  fs.copyFileSync(path.join(resources,'backend/genesis/runtime/resources/minigene-h3-support.zip'),path.join(source,'support/minigene-h3-support.zip'));
  const pkg = JSON.parse(fs.readFileSync(path.join(ROOT, 'package.json')));
  fs.writeFileSync(path.join(source, 'package.json'), JSON.stringify({name:pkg.name, version:pkg.version, type:'module', main:pkg.main}));
  const metadata = {version:pkg.version, releaseTrack:'minimax-h3-16gb', buildId, electron:'41.0.2', builtAt:new Date().toISOString()};
  fs.writeFileSync(path.join(source, 'dist/build-info.json'), JSON.stringify(metadata));
  await shared.asar.createPackage(source, path.join(resources, 'app.asar'));
  await stamp(path.join(app, 'Genesis.exe'), path.join(resources, 'app.asar'), pkg.version);
  const identity = {...metadata, track:metadata.releaseTrack, runtime:{electron:'41.0.2', platform:'win32', arch:'x64', pythonAbi:'cp313'}, repository:'pronisskor/Genesis_newPY'};
  fs.writeFileSync(path.join(resources, 'update-release.json'), JSON.stringify(identity));
  fs.writeFileSync(path.join(app, 'startup.json'), JSON.stringify({schema_version:1, generation_runtime_root:'resources/runtime',
    generation_runtime_sha256:sha(path.join(resources, 'runtime/generation-runtime.json')), data_root:'../app-data'}));
  fs.writeFileSync(path.join(output, 'Genesis_newPY.cmd'), '@echo off\r\nsetlocal\r\nset "GENESIS_UPDATES_DISABLED=0"\r\nstart "" /D "%~dp0app" "%~dp0app\\Genesis.exe"\r\nendlocal\r\n');
  const mutable = {};
  function inventory(folder, prefix) {
    for (const row of fs.readdirSync(folder, {withFileTypes:true})) {
      const name = prefix + '/' + row.name;
      if (row.isDirectory()) inventory(path.join(folder, row.name), name);
      else mutable[name] = sha(path.join(folder, row.name));
    }
  }
  inventory(path.join(resources, 'backend'), 'resources/backend');
  for (const name of ['Genesis.exe','resources/app.asar','resources/updater/updater.py','resources/update-release.json']) mutable[name] = sha(path.join(app, name));
  const result = {passed:true, version:pkg.version, buildId, repository:identity.repository, track:identity.track,
    program:app, distribution:output, runtime:runtimeInfo, files:mutable, executable_asar_integrity_verified:true,
    renderer_preserved_from:'MiniGene 0.1.41', program_sdk:{repository:installed.repository, version:installed.version},
    retired_features:retired, qwen_image_packaged:false, video_aspect_ratio_menu:ratioMenu,
    music, resultMediaLoading, queueStartAdmission, compactResultCards, projectTransition, h3ReferenceActions,
    legacy_h3_python_packaged:false, automatic_updates_enabled:true};
  fs.writeFileSync(path.join(output, 'BUILD.json'), JSON.stringify(result, null, 2));
  console.log('NEWPY_PROGRAM_BUILT', JSON.stringify({version:pkg.version, buildId, files:Object.keys(mutable).length}));
}

if (require.main === module) {
  const [base, runtime, out, id, flag] = process.argv.slice(2);
  build(path.resolve(base), path.resolve(runtime), path.resolve(out), id, flag === '--link-files').catch(error => {console.error(error);process.exitCode=1});
}
module.exports = {build, stamp, patchBackendStartup};
