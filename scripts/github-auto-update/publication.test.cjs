'use strict';

// Run the actual YAML publication block in Windows PowerShell, using only an
// owned native gh.cmd/Node fixture. No real gh, credentials or network is used.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const { createRequire } = require('node:module');
const { spawn, spawnSync } = require('node:child_process');
const PER_FIXTURE_MS = 60000;
const TOTAL_MS = 900000;
const root = path.resolve(__dirname, '../..');
const builder = createRequire(require.resolve('electron-builder/package.json'));
const yaml = createRequire(builder.resolve('app-builder-lib/package.json'))('js-yaml');
const track = ['base','minimax'].includes(process.argv[2]) ? process.argv[2] : 'base';
const workflow = yaml.load(fs.readFileSync(path.join(root, `.github/workflows/${track}-program-release.yml`), 'utf8'));
const job = workflow.jobs['build-verify-publish'];
const publication = job.steps.find(step => step.name === 'Publish new immutable versioned assets');
assert.equal(publication.shell, 'powershell');
assert.equal(job['runs-on'], 'windows-latest');
assert.equal(job.steps.find(step => step.uses === 'actions/setup-node@v4').with['node-version'], '24.15.0');
assert.equal(job.steps.find(step => step.uses === 'pnpm/action-setup@v4').with.version, '10.30.3');
assert.equal(job.steps.find(step => step.uses === 'actions/setup-python@v5').with['python-version'], '3.13.12');
assert.deepEqual(Object.keys(workflow.on), track === 'base' ? ['push', 'workflow_dispatch'] : ['workflow_call','workflow_dispatch']);
if (track === 'base') {
  assert.deepEqual(workflow.on.push.branches, ['main']);
  assert.deepEqual(workflow.on.workflow_dispatch, {});
}
assert.equal(workflow.concurrency['cancel-in-progress'], false);
assert.equal(publication.env.GH_TOKEN, '${{ github.token }}');

const version = JSON.parse(fs.readFileSync(path.join(root, 'package.json'), 'utf8')).version;
const buildId = '20991231.1';
const tag = `${track}-v${version}-${buildId}`;
const names = [`Genesis-${track}-${version}-${buildId}.zip`, `Genesis-${track}-bootstrap-${version}-${buildId}.zip`,
  `${track}-update.json`, `${track}-program-inventory.json`, 'SHA256SUMS.txt'];
const records = path.resolve(root, process.env.GENESIS_PUBLICATION_RECORDS || 'docs/maintenance/publication-regression');
const run = path.join(records, `run-${Date.now()}-${crypto.randomBytes(3).toString('hex')}`);
fs.mkdirSync(run, { recursive: true });
const ps = path.join(process.env.SystemRoot, 'System32/WindowsPowerShell/v1.0/powershell.exe');
assert.ok(fs.existsSync(ps), 'Windows PowerShell 5.1 must actually be present');
const quote = value => `'${value.replaceAll("'", "''")}'`;
const results = [];

function readTrace(file) {
  if (!fs.existsSync(file)) return [];
  return fs.readFileSync(file, 'utf8').split(/\r?\n/).filter(Boolean).flatMap(line => {
    try { return [JSON.parse(line)]; } catch { return []; } // a live writer may have an incomplete final line
  });
}

function formatFailure(result) {
  return JSON.stringify({ error: result?.error?.message, code: result?.error?.code,
    status: result?.status, signal: result?.signal, elapsedMs: result?.elapsedMs,
    pid: result?.pid, cleanup: result?.cleanup, closeObserved: result?.closeObserved,
    lastEvent: result?.trace?.at(-1), lastCall: result?.lastCall,
    stdout: result?.stdout, stderr: result?.stderr }, null, 2);
}

// Observe real child lifecycle without hiding partial output behind assert.ifError.
// Only an owned, still-running child can be targeted by the timeout cleanup.
async function executeNativeFixture({ command, args, cwd, env, traceFile,
  timeoutMs = PER_FIXTURE_MS, deadline = performance.now() + TOTAL_MS }) {
  const started = performance.now();
  const remaining = deadline - started;
  const budget = Math.min(timeoutMs, remaining);
  let printed = 0;
  const pump = () => {
    const events = readTrace(traceFile);
    for (const event of events.slice(printed)) process.stdout.write(`[native lifecycle] ${JSON.stringify(event)}\n`);
    printed = events.length;
  };
  const event = (name, extra = {}) => {
    fs.appendFileSync(traceFile, JSON.stringify({ at: new Date().toISOString(), event: name, ...extra }) + '\n');
    pump();
  };
  event('fixture-launch', { budgetMs: Math.max(0, Math.floor(budget)) });
  if (budget <= 0) {
    const error = Object.assign(new Error('Total publication fixture budget exhausted before launch'), { code: 'ETOTALBUDGET' });
    event('fixture-budget-exhausted');
    return { error, status: null, stdout: '', stderr: '', elapsedMs: 0, trace: readTrace(traceFile) };
  }
  fs.writeFileSync(path.join(cwd, 'stdout.log'), '');
  fs.writeFileSync(path.join(cwd, 'stderr.log'), '');
  return await new Promise(resolve => {
    let stdout = '', stderr = '', error, status = null, signal = null;
    let exited = false, closed = false, finished = false, timingOut = false, cleanup;
    let timer, poll, closeFallback;
    const child = spawn(command, args, { cwd, env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] });
    const finish = () => {
      if (finished) return;
      finished = true; clearTimeout(timer); clearInterval(poll); clearTimeout(closeFallback);
      event('fixture-return', { pid: child.pid, status, signal, timedOut: timingOut, closeObserved: closed });
      const trace = readTrace(traceFile);
      resolve({ stdout, stderr, error, status, signal, pid: child.pid, cleanup,
        closeObserved: closed, timedOut: timingOut, elapsedMs: Math.round(performance.now() - started), trace,
        lastCall: trace.filter(item => item.event === 'gh-start' || item.event === 'gh-cmd-enter').at(-1) });
    };
    child.once('spawn', () => event('native-spawn', { pid: child.pid }));
    child.stdout.setEncoding('utf8'); child.stderr.setEncoding('utf8');
    for (const [stream, filename] of [[child.stdout, 'stdout.log'], [child.stderr, 'stderr.log']]) {
      stream.on('data', chunk => {
        if (filename === 'stdout.log') stdout += chunk; else stderr += chunk;
        fs.appendFileSync(path.join(cwd, filename), chunk);
        process.stdout.write(`[native ${filename} ${new Date().toISOString()}] ${chunk}`);
      });
    }
    child.once('error', problem => { error = problem; event('native-error', { code: problem.code }); });
    child.once('exit', (code, sig) => { exited = true; status = code; signal = sig; event('native-exit', { pid: child.pid, status, signal }); });
    child.once('close', (code, sig) => {
      closed = true; status = code; signal = sig;
      if (!timingOut) finish();
    });
    poll = setInterval(pump, 200);
    timer = setTimeout(() => {
      timingOut = true;
      error = Object.assign(new Error(`Native fixture exceeded ${Math.floor(budget)}ms budget`),
        { code: remaining < timeoutMs ? 'ETOTALBUDGET' : 'ETIMEDOUT' });
      event('native-timeout', { pid: child.pid, budgetMs: Math.floor(budget), childAlreadyExited: exited });
      if (!exited && child.pid) {
        const killer = spawnSync(path.join(env.SystemRoot, 'System32/taskkill.exe'), ['/PID', String(child.pid), '/T', '/F'],
          { windowsHide: true, timeout: 5000, encoding: 'utf8' });
        cleanup = { ownedPid: child.pid, tree: true, status: killer.status, error: killer.error?.message };
        event('owned-tree-cleanup', cleanup);
      }
      // Bound pipe-drain cleanup too; a failed cleanup is reported, never a pass.
      closeFallback = setTimeout(() => {
        child.stdout.destroy(); child.stderr.destroy(); child.unref(); finish();
      }, 1000);
    }, Math.max(1, Math.floor(budget)));
  });
}

// Kept in this checker so the fixture is reviewed with its behavioral tests.
function fakeGh() {
  const fs = require('node:fs');
  const path = require('node:path');
  const crypto = require('node:crypto');
  const args = process.argv.slice(2);
  const scenario = process.env.FAKE_GH_CASE;
  const trace = (event, extra = {}) => fs.appendFileSync(process.env.FAKE_GH_TRACE,
    JSON.stringify({ at: new Date().toISOString(), event, scenario, pid: process.pid,
      call: args.slice(0, 3), endpoint: args.find(arg => arg.startsWith('repos/')), ...extra }) + '\n');
  trace('gh-start');
  process.on('exit', code => trace('gh-end', { exitCode: code }));
  const stateFile = process.env.FAKE_GH_STATE;
  const state = fs.existsSync(stateFile) ? JSON.parse(fs.readFileSync(stateFile, 'utf8')) : { calls: [], draft: false, published: false, uploads: [] };
  const save = () => fs.writeFileSync(stateFile, JSON.stringify(state));
  state.calls.push(args); save();
  const fail = (message, code = 1) => { if (message) process.stderr.write(message + '\n'); save(); process.exit(code); };
  const output = value => { process.stdout.write(JSON.stringify(value) + '\n'); save(); };
  const newId = 422683440;
  const endpoint = args.find(arg => arg.startsWith('repos/'));
  if (args[0] === 'release' && args[1] === 'view') fail('release not found'); // observed old workflow behavior
  if (args[0] === 'api' && args.some(a => a.includes('/releases?'))) {
    if (!args.includes('--paginate') || !args.includes('--slurp')) fail('Fixture requires all release pages');
    if (state.draft) {
      if (scenario === 'discovery-query-error') fail('fixture created draft listing failed', 7);
      if (scenario === 'discovery-malformed') { process.stdout.write('{broken\n'); return; }
      if (scenario === 'discovery-missing') return output([[]]);
      const created = { id: newId, tag_name: process.env.RELEASE_TAG, draft: true };
      if (scenario === 'discovery-string-id') created.id = String(newId);
      if (scenario === 'discovery-zero-id') created.id = 0;
      if (scenario === 'discovery-not-draft') created.draft = false;
      if (scenario === 'discovery-duplicate') return output([[created], [{ ...created, id: newId + 1 }]]);
      // A different old draft must never be inspected or published. New draft is on a later page.
      return output([[{ id: newId - 1, tag_name: 'unrelated', draft: true }], [created]]);
    }
    if (scenario === 'query-error') fail('fixture repository query failed', 7);
    if (scenario === 'query-nonzero-json') { process.stdout.write('[[]]\n'); fail('', 7); }
    if (scenario === 'query-empty') return;
    if (scenario === 'query-malformed') { process.stdout.write('{broken\n'); return; }
    if (scenario === 'query-error-object') return output({ message: 'fixture error' });
    if (scenario === 'query-invalid-entry') return output([[{ message: 'missing tag' }]]);
    if (scenario === 'existing-published' || scenario === 'existing-draft') {
      return output([[{ id: newId - 1, tag_name: process.env.RELEASE_TAG, draft: scenario === 'existing-draft' }]]);
    }
    if (scenario === 'existing-later-page') return output([[{ id: 1, tag_name: 'unrelated', draft: false }], [{ id: newId - 1, tag_name: process.env.RELEASE_TAG, draft: false }]]);
    return output(scenario === 'absent-with-other-releases' ? [[{ id: 1, tag_name: 'unrelated', draft: false }], []] : [[]]);
  }
  if (args[0] === 'release' && args[1] === 'create') {
    if (scenario === 'create-race') fail('fixture release already exists', 2);
    if (!args.includes('--verify-tag')) fail('Fixture forbids creating tags');
    state.draft = args.includes('--draft');
    state.createdId = newId;
    state.uploads = args.filter(a => fs.existsSync(a) && fs.statSync(a).isFile())
      .map(a => ({ name: path.basename(a), size: fs.statSync(a).size, state: 'uploaded', digest: 'sha256:'+crypto.createHash('sha256').update(fs.readFileSync(a)).digest('hex') }));
    if (scenario === 'partial-upload') { state.uploads = state.uploads.slice(0, 2); fail('fixture upload failed'); }
    if (scenario === 'create-error') fail('fixture create failed');
    state.published = !state.draft;
    save(); process.stdout.write('https://github.com/pronisskor/Genesis/releases/tag/untagged-fixture\n'); return;
  }
  if (endpoint === 'repos/pronisskor/Genesis/branches/main') return output({commit:{sha:scenario.includes('main-advanced')?'b'.repeat(40):process.env.GENESIS_RELEASE_SOURCE_SHA}});
  if (endpoint === 'repos/pronisskor/Genesis/git/ref/tags/'+process.env.RELEASE_TAG) return output({object:{type:'commit',sha:scenario==='source-mismatch'?'b'.repeat(40):process.env.GENESIS_RELEASE_SOURCE_SHA}});
  if (args[0] === 'api' && args.some(a => a.includes('/releases/tags/'))) {
    fail('HTTP 404: draft is not available by tag');
  }
  if (args[0] === 'api' && args.includes('--method') && args[args.indexOf('--method') + 1] === 'PATCH') {
    if (scenario === 'publish-error') fail('fixture publish denied');
    if (endpoint !== `repos/pronisskor/Genesis/releases/${state.createdId}` || !state.draft || state.uploads.length !== 5 || !args.includes('-F') || !args.includes('draft=false')) fail('Fixture refuses publication outside newly created complete draft ID');
    state.draft = false; state.published = true; state.publishedId = state.createdId; save(); return output({ id: state.createdId, tag_name: process.env.RELEASE_TAG, draft: false });
  }
  if (args[0] === 'api' && endpoint === `repos/pronisskor/Genesis/releases/${state.createdId}`) {
    if (scenario === 'asset-query-error') fail('fixture draft verification query failed');
    const remote = { id: state.createdId, draft: state.draft, tag_name: process.env.RELEASE_TAG, assets: structuredClone(state.uploads) };
    if (scenario === 'id-mismatch') remote.id++;
    if (scenario === 'id-string') remote.id = String(remote.id);
    if (scenario === 'asset-missing') remote.assets.pop();
    if (scenario === 'asset-extra') remote.assets.push({ name: 'extra.zip', size: 1, state: 'uploaded' });
    if (scenario === 'asset-wrong-size') remote.assets[0].size++;
    if (scenario === 'asset-wrong-digest') remote.assets[0].digest='sha256:'+'f'.repeat(64);
    if (scenario === 'asset-missing-digest') delete remote.assets[0].digest;
    if (scenario === 'asset-incomplete') remote.assets[0].state = 'starter';
    if (scenario === 'asset-duplicate') remote.assets[1].name = remote.assets[0].name;
    if (scenario === 'wrong-tag') remote.tag_name = 'another-tag';
    if (scenario === 'not-draft') remote.draft = false;
    return output(remote);
  }
  fail('Unexpected fixture gh command: ' + JSON.stringify(args));
}

const cases = [
  ['main-advanced', true, false],
  ['absent', true], ['absent-with-other-releases', true],
  ['existing-published', false], ['existing-draft', false], ['existing-later-page', false],
  ['query-error', false], ['query-nonzero-json', false], ['query-empty', false],
  ['query-malformed', false], ['query-error-object', false], ['query-invalid-entry', false],
  ['create-race', false], ['create-error', false], ['partial-upload', false],
  ['asset-query-error', false], ['asset-missing', false], ['asset-extra', false], ['asset-wrong-size', false],
  ['asset-incomplete', false], ['asset-duplicate', false], ['wrong-tag', false], ['not-draft', false],
  ['asset-wrong-digest', false], ['asset-missing-digest', false], ['source-mismatch', false],
  ['publish-error', false], ['local-missing', false], ['local-extra', false],
  ['discovery-query-error', false], ['discovery-malformed', false], ['discovery-missing', false],
  ['discovery-duplicate', false], ['discovery-string-id', false], ['discovery-zero-id', false],
  ['discovery-not-draft', false], ['id-mismatch', false], ['id-string', false]
];
if (track === 'minimax') cases.push(['manual-main-advanced',true,true]);

async function main(selectedCases = cases) {
  const deadline = performance.now() + TOTAL_MS;
  let activeResult;
try {
  for (const [scenario, success, expectedPublished = success] of selectedCases) {
    const cwd = path.join(run, `${scenario} fixture`); // exercise paths with spaces
    const bin = path.join(cwd, 'owned-bin');
    const assets = path.join(cwd, `build/github-auto-update/${track === 'base' ? '' : track+'/'}${buildId}/assets`);
    fs.mkdirSync(bin, { recursive: true }); fs.mkdirSync(assets, { recursive: true });
    fs.writeFileSync(path.join(cwd, 'package.json'), JSON.stringify({ version }));
    for (const name of names) fs.writeFileSync(path.join(assets, name), `owned fixture ${name}\n`);
    if (scenario === 'local-missing') fs.unlinkSync(path.join(assets, names[0]));
    if (scenario === 'local-extra') fs.writeFileSync(path.join(assets, 'unintended.zip'), 'owned fixture');
    fs.writeFileSync(path.join(bin, 'fake-gh.cjs'), `(${fakeGh.toString()})();\n`);
    fs.writeFileSync(path.join(bin, 'gh.cmd'), `@echo off\r\necho {"at":"%DATE% %TIME%","event":"gh-cmd-enter","scenario":"%FAKE_GH_CASE%","clock":"local"} >> "%FAKE_GH_TRACE%"\r\n"${process.execPath}" "%~dp0fake-gh.cjs" %*\r\nset "fixtureCode=%ERRORLEVEL%"\r\necho {"at":"%DATE% %TIME%","event":"gh-cmd-exit","scenario":"%FAKE_GH_CASE%","exitCode":%fixtureCode%,"clock":"local"} >> "%FAKE_GH_TRACE%"\r\nexit /b %fixtureCode%\r\n`, 'ascii');
    const stateFile = path.join(cwd, 'FAKE_STATE.json');
    const harness = path.join(cwd, 'actual-publication.ps1');
    const traceFile = path.join(cwd, 'lifecycle.jsonl');
    const preamble = `function Write-FixtureEvent([string]$name) { [IO.File]::AppendAllText($env:FAKE_GH_TRACE, ('{"at":"' + [DateTime]::UtcNow.ToString('o') + '","event":"' + $name + '","pid":' + $PID + '}') + [Environment]::NewLine) }\nWrite-FixtureEvent 'ps-entry'\n$ErrorActionPreference = 'Stop'\nif ($PSVersionTable.PSVersion.Major -ne 5 -or $PSVersionTable.PSEdition -ne 'Desktop') { throw 'Expected actual Windows PowerShell 5.1' }\nWrite-FixtureEvent 'gh-bind-start'\nif (-not [IO.File]::Exists(${quote(path.join(bin, 'gh.cmd'))})) { throw 'Owned fake gh was not found' }\nMicrosoft.PowerShell.Utility\\Set-Alias -Name gh -Value ${quote(path.join(bin, 'gh.cmd'))} -Scope Script -Option ReadOnly\nif ((Microsoft.PowerShell.Utility\\Get-Alias -Name gh -Scope Script).Definition -ne ${quote(path.join(bin, 'gh.cmd'))}) { throw 'Owned fake gh was not selected' }\nWrite-FixtureEvent 'gh-bind-ready'\nWrite-Output ('POWERSHELL_VERSION=' + $PSVersionTable.PSVersion)\nWrite-FixtureEvent 'ps-ready'\n`;
    fs.writeFileSync(harness, preamble + "try {\n" + publication.run + "\nWrite-FixtureEvent 'ps-complete'\n} catch { Write-FixtureEvent 'ps-error'; throw } finally { Write-FixtureEvent 'ps-exit' }\nexit 0\n", 'utf8');
    // An allowlisted environment never passes GitHub credentials to the fixture.
    const env = { SystemRoot: process.env.SystemRoot, WINDIR: process.env.SystemRoot,
      COMSPEC: path.join(process.env.SystemRoot, 'System32/cmd.exe'), PATHEXT: '.COM;.EXE;.BAT;.CMD',
      PATH: [bin, path.dirname(process.execPath), path.join(process.env.SystemRoot, 'System32')].join(';'),
      PSModulePath: path.join(path.dirname(ps), 'Modules'),
      TEMP: cwd, TMP: cwd, USERPROFILE: cwd, APPDATA: cwd, LOCALAPPDATA: cwd,
      RELEASE_TAG: tag, GENESIS_BUILD_ID: buildId, GENESIS_CI_VERIFICATION_SHA256: '0'.repeat(64), GENESIS_RELEASE_SOURCE_SHA: 'a'.repeat(40),
      GITHUB_OUTPUT: path.join(cwd,'outputs.env'), GENESIS_REQUIRE_CURRENT_MAIN: scenario === 'manual-main-advanced' ? 'false' : 'true',
      FAKE_GH_CASE: scenario, FAKE_GH_STATE: stateFile, FAKE_GH_TRACE: traceFile };
    let result;
    try {
      result = await executeNativeFixture({ command: ps, args: ['-NoLogo', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File', harness],
        cwd, env, traceFile, deadline });
      activeResult = result;
    } finally {
      // Keep the exact input bytes as evidence without leaving a package.json
      // fixture that the code-edit product-package protection also matches.
      fs.renameSync(path.join(cwd, 'package.json'), path.join(cwd, 'fixture-package.json'));
    }
    fs.writeFileSync(path.join(cwd, 'stdout.log'), result.stdout || '');
    fs.writeFileSync(path.join(cwd, 'stderr.log'), result.stderr || '');
    const state = fs.existsSync(stateFile) ? JSON.parse(fs.readFileSync(stateFile, 'utf8')) : { calls: [], published: false };
    const calls = state.calls;
    const creates = calls.filter(a => a[0] === 'release' && a[1] === 'create');
    const edits = calls.filter(a => a[0] === 'api' && a.includes('--method') && a[a.indexOf('--method') + 1] === 'PATCH');
    const listings = calls.filter(a => a[0] === 'api' && a.some(x => x.includes('/releases?')));
    const inspections = calls.filter(a => a[0] === 'api' && a.includes(`repos/pronisskor/Genesis/releases/${state.createdId}`) && !a.includes('--method'));
    results.push({ scenario, expectedSuccess: success, exitCode: result.status, error: result.error?.message,
      published: state.published, draft: state.draft, calls: calls.map(a => a.slice(0, 3)), elapsedMs: result.elapsedMs,
      pid: result.pid, closeObserved: result.closeObserved, lastCall: result.lastCall, lifecycle: result.trace });
    assert.ifError(result.error);
    assert.match(result.stdout, /POWERSHELL_VERSION=5\.1\./);
    assert.equal(result.status === 0, success, `${scenario}: ${result.stderr}`);
    assert.equal(state.published, expectedPublished, `${scenario}: draft/publication boundary`);
    const outputFile = path.join(cwd,'outputs.env');
    assert.equal(fs.existsSync(outputFile) && fs.readFileSync(outputFile,'utf8').includes('published=true'), expectedPublished, `${scenario}: downstream dispatch requires actual publication`);
    if (expectedPublished) {
      assert.equal(creates.length, 1); assert.equal(edits.length, 1);
      assert.ok(creates[0].includes('--draft'));
      assert.ok(creates[0].includes('--verify-tag'));
      assert.equal(state.uploads.length, names.length);
      assert.equal(listings.length, 2, 'preflight and post-create discovery both list all pages');
      assert.equal(inspections.length, 1);
      assert.equal(state.publishedId, state.createdId, 'publish only newly created ID');
      assert.equal(typeof state.publishedId, 'number');
      const createIndex = calls.findIndex(a => a === creates[0]);
      const discoveryIndex = calls.indexOf(listings[1]);
      const inspectIndex = calls.indexOf(inspections[0]);
      const editIndex = calls.findIndex(a => a === edits[0]);
      assert.ok(calls.indexOf(listings[0]) < createIndex && createIndex < discoveryIndex && discoveryIndex < inspectIndex && inspectIndex < editIndex, 'preflight -> draft upload -> paginated discovery -> ID inspect -> ID publish');
    } else {
      assert.equal(edits.length, scenario === 'publish-error' ? 1 : 0, `${scenario}: no premature publish`);
      if (/^(existing-|query-|local-)/.test(scenario)) assert.equal(creates.length, 0, `${scenario}: fail closed before create`);
      if (scenario === 'partial-upload' || scenario.startsWith('asset-') || scenario === 'publish-error') assert.equal(state.draft, true);
    }
    if (scenario.startsWith('discovery-') || scenario.startsWith('id-')) assert.equal(state.draft, true);
    for (const call of edits) {
      assert.ok(call.includes(`repos/pronisskor/Genesis/releases/${state.createdId}`));
      assert.ok(call.includes('-F') && call.includes('draft=false'));
    }
    assert.ok(calls.every(a => a[1] !== 'edit' && !a.some(x => x.includes('/releases/tags/'))), 'draft tag lookup would return 404; never use it or gh edit');
    assert.ok(calls.every(a => !a.includes('--clobber') && a[1] !== 'delete'));
    process.stdout.write(`PASS Windows PowerShell ${scenario}\n`);
  }
  const report = { passed: true, track, results, realPowerShell: true, realGitHub: false, credentials: false,
    programIntegrationRerun: false, evidence: path.relative(root, run), hosted: process.env.GITHUB_ACTIONS === 'true',
    perFixtureMs: PER_FIXTURE_MS, totalMs: TOTAL_MS, elapsedMs: Math.round(TOTAL_MS - (deadline - performance.now())) };
  fs.writeFileSync(path.join(run, 'RESULT.json'), JSON.stringify(report, null, 2) + '\n');
  process.stdout.write(JSON.stringify({ passed: true, scenarios: selectedCases.length, evidence: report.evidence,
    realPowerShell: 'Windows PowerShell 5.1', realGitHub: false, published: false, elapsedMs: report.elapsedMs }) + '\n');
  return report;
} catch (error) {
  const diagnostics = formatFailure(activeResult);
  fs.writeFileSync(path.join(run, 'RESULT.json'), JSON.stringify({ passed: false, results, error: error.message,
    diagnostics: JSON.parse(diagnostics), hosted: process.env.GITHUB_ACTIONS === 'true' }, null, 2) + '\n');
  process.stderr.write(`Captured native failure context: ${diagnostics}\nEvidence: ${path.relative(root, run)}\n`);
  error.message += `\nCaptured native failure context: ${diagnostics}\nEvidence: ${path.relative(root, run)}`;
  throw error;
}
}

module.exports = { main, executeNativeFixture, formatFailure, PER_FIXTURE_MS, TOTAL_MS, cases };
if (require.main === module) main().catch(error => { process.stderr.write(`${error.stack}\n`); process.exitCode = 1; });
