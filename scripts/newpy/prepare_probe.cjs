// An isolated older-build installation for the production updater integration check.
const fs = require('node:fs'), path = require('node:path');
const shared = require('../github-auto-update/build.cjs');
const [distribution, output, buildId] = process.argv.slice(2).map((x, i) => i < 2 ? path.resolve(x) : x);
if (fs.existsSync(output)) throw Error('Probe output must be fresh');
const from = path.join(distribution, 'app'), app = path.join(output, 'app');
fs.mkdirSync(app, {recursive:true});
for (const row of fs.readdirSync(from, {withFileTypes:true})) {
  if (row.isFile() && !['installation.json','h3-models.json','startup.json'].includes(row.name))
    fs.copyFileSync(path.join(from,row.name), path.join(app,row.name));
  if (row.name === 'locales') fs.cpSync(path.join(from,row.name),path.join(app,row.name),{recursive:true});
}
const info = JSON.parse(fs.readFileSync(path.join(distribution, 'BUILD.json')));
for (const name of [...Object.keys(info.files), 'resources/default_app.asar',
  'resources/runtime/python.exe','resources/runtime/python313.dll','resources/runtime/python313.zip']) {
  const target = path.join(app,name); fs.mkdirSync(path.dirname(target),{recursive:true});
  fs.copyFileSync(path.join(from,name),target);
}
const source = path.join(output, 'probe-source');
shared.asar.extractAll(path.join(app,'resources/app.asar'),source);
const buildFile = path.join(source,'dist/build-info.json');
const metadata = JSON.parse(fs.readFileSync(buildFile)); metadata.buildId = buildId;
fs.writeFileSync(buildFile,JSON.stringify(metadata));
const release = JSON.parse(fs.readFileSync(path.join(app,'resources/update-release.json')));
release.buildId = buildId;
fs.writeFileSync(path.join(app,'resources/update-release.json'),JSON.stringify(release));
// The probe deliberately reuses the already verified common runtime, without another Python installation.
const startup = JSON.parse(fs.readFileSync(path.join(from,'startup.json')));
startup.generation_runtime_root = path.join(from,'resources/runtime');
fs.writeFileSync(path.join(app,'startup.json'),JSON.stringify(startup));
shared.asar.createPackage(source,path.join(app,'resources/app.asar')).then(async () => {
  // Reuse the public builder's PE stamping and ASAR integrity implementation.
  await require('./build.cjs').stamp(path.join(app,'Genesis.exe'),path.join(app,'resources/app.asar'),info.version);
  console.log('NEWPY_PROBE_PREPARED',buildId);
}).catch(e=>{console.error(e);process.exitCode=1});
