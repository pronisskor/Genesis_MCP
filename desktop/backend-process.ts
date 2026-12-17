import { spawn, type ChildProcess } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import path from 'node:path'
import type { GenerationRuntimeContext } from './generation-runtime.js'

export interface Connection { baseUrl: string; token: string }

export class BackendProcess {
  private child: ChildProcess | undefined
  private connection: Connection | undefined
  private stopping: Promise<void> | undefined
  async start(paths: { root: string; code: string; python: string; generationRuntime?: GenerationRuntimeContext; modelRoot?: string; addonRoot?: string; releaseTrack?:string; cut?:{runtime:string;models:string;cuda:string;ffmpeg:string} }): Promise<Connection> {
    if (this.stopping) await this.stopping
    if (this.connection) return this.connection
    if (this.child && this.child.exitCode === null && this.child.signalCode === null) {
      throw new Error('Genesis 서비스의 시작 또는 종료 확인이 진행 중입니다.')
    }
    const runtime = paths.generationRuntime ?? { mode: 'legacy', python_executable: paths.python,
      runtime_root: null, identity_path: null, identity_sha256: null }
    if (runtime.python_executable !== paths.python) throw Error('Genesis 생성 실행환경과 서비스 interpreter가 다릅니다.')
    const token = randomBytes(32).toString('hex')
    const bootstrap = "import sys,runpy; sys.path.insert(0,sys.argv.pop(1)); runpy.run_module('genesis.runtime.server',run_name='__main__')"
    const code = path.resolve(paths.code)
    const installation = path.basename(code).toLowerCase() === 'backend' &&
      path.basename(path.dirname(code)).toLowerCase() === 'resources' ? path.dirname(path.dirname(code)) : undefined
    const child = spawn(paths.python, ['-B', '-u', '-c', bootstrap, paths.code, '--data-root', paths.root,
      ...(paths.modelRoot ? ['--model-root', paths.modelRoot] : []),
      ...(installation ? ['--installation-root', installation] : [])], {
      windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'],
      env: { ...process.env, GENESIS_RELEASE_TRACK:paths.releaseTrack??'base', GENESIS_VIDEO_ADDON_ROOT:paths.releaseTrack&&paths.releaseTrack!=='base'?(paths.addonRoot??process.env.GENESIS_VIDEO_ADDON_ROOT??''):'', ...(paths.cut?{GENESIS_CUT_RUNTIME:paths.cut.runtime,GENESIS_CUT_MODELS:paths.cut.models,GENESIS_CUT_CUDA_DLLS:paths.cut.cuda,GENESIS_FFMPEG:paths.cut.ffmpeg}:{}), GENESIS_GENERATION_RUNTIME_CONTEXT: JSON.stringify(runtime), GENESIS_SESSION_TOKEN: token, PYTHONDONTWRITEBYTECODE: '1', HF_HUB_OFFLINE: '1', TRANSFORMERS_OFFLINE: '1' },
    })
    this.child = child
    child.stderr?.on('data', () => { /* Session tokens and user prompts are never forwarded into app logs. */ })
    let buffer = ''
    const port = await new Promise<number>((resolve, reject) => {
      const timeout = setTimeout(() => reject(new Error('Genesis 서비스 시작 시간이 초과됐습니다.')), 30000)
      child.once('error', error => { clearTimeout(timeout); reject(error) })
      child.once('exit', () => { clearTimeout(timeout); reject(new Error('Genesis 서비스가 종료됐습니다.')) })
      child.stdout?.on('data', chunk => {
        buffer += String(chunk)
        while (buffer.includes('\n')) {
          const split = buffer.indexOf('\n'), line = buffer.slice(0, split)
          buffer = buffer.slice(split + 1)
          try {
            const message = JSON.parse(line)
            if (message.event === 'listening' && Number.isInteger(message.port)) { clearTimeout(timeout); resolve(message.port) }
          } catch { /* Other output is ignored. */ }
        }
      })
    }).catch(async error => { await this.stop(); throw error })
    const connection = { baseUrl: `http://127.0.0.1:${port}`, token }
    for (let attempt = 0; attempt < 150; attempt++) {
      try {
        const response = await fetch(connection.baseUrl + '/health', { headers: { 'X-Genesis-Token': token } })
        if (response.ok) { this.connection = connection; return connection }
      } catch { /* Wait for uvicorn startup. */ }
      if (child.exitCode !== null) break
      await new Promise(resolve => setTimeout(resolve, 100))
    }
    await this.stop()
    throw new Error('Genesis 서비스 준비 확인에 실패했습니다.')
  }

  async stop(): Promise<void> {
    if (this.stopping) return this.stopping
    const child = this.child
    this.connection = undefined
    if (!child?.pid || child.exitCode !== null || child.signalCode !== null) {
      this.child = undefined
      return
    }
    this.stopping = new Promise<void>((resolve, reject) => {
      let settled = false
      const finish = (error?: Error) => {
        if (settled) return
        settled = true
        clearTimeout(timeout)
        child.removeListener('exit', exited)
        if (error) reject(error)
        else { if (this.child === child) this.child = undefined; resolve() }
      }
      const exited = () => finish()
      const timeout = setTimeout(() => finish(new Error('Genesis 서비스의 실제 종료를 확인하지 못했습니다.')), 30000)
      child.once('exit', exited)
      if (child.exitCode !== null || child.signalCode !== null) { finish(); return }
      if (process.platform === 'win32') {
        const killer = spawn('taskkill.exe', ['/PID', String(child.pid), '/T', '/F'], { windowsHide: true, stdio: 'ignore' })
        killer.once('exit', code => {
          if (code !== 0 && child.exitCode === null && child.signalCode === null) {
            finish(new Error('Genesis 소유 서비스 트리 종료에 실패했습니다.'))
          }
        })
        killer.once('error', () => {
          try { if (!child.kill()) finish(new Error('Genesis 소유 서비스를 종료하지 못했습니다.')) }
          catch { finish(new Error('Genesis 소유 서비스를 종료하지 못했습니다.')) }
        })
      } else {
        try { if (!child.kill('SIGTERM')) finish(new Error('Genesis 소유 서비스를 종료하지 못했습니다.')) }
        catch { finish(new Error('Genesis 소유 서비스를 종료하지 못했습니다.')) }
      }
    }).finally(() => { this.stopping = undefined })
    return this.stopping
  }
}
