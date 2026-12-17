import fs from 'node:fs'
if(!fs.existsSync('dist/index.html'))throw Error('Build the renderer first')
const buildId = process.env.GENESIS_BUILD_ID
if (!buildId || !/^\d{8}\.\d{1,14}$/.test(buildId)) throw Error('GENESIS_BUILD_ID must be an immutable unique build ID')
const releaseTrack = process.env.GENESIS_RELEASE_TRACK || 'base'
if (!['base','minimax'].includes(releaseTrack)) throw Error('GENESIS_RELEASE_TRACK must be base or minimax')
fs.writeFileSync('dist/build-info.json',JSON.stringify({builtAt:new Date().toISOString(),releaseTrack,buildId,
  version:JSON.parse(fs.readFileSync('package.json','utf8')).version,electron:'41.0.2'})+'\n')
