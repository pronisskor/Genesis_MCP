import { createHash } from 'node:crypto'
import { existsSync, lstatSync, readFileSync, realpathSync } from 'node:fs'
import path from 'node:path'

export interface GenerationRuntimeContext {
  mode: 'legacy' | 'common'
  python_executable: string
  runtime_root: string | null
  identity_path: string | null
  identity_sha256: string | null
}

const hash = (file: string) => createHash('sha256').update(readFileSync(file)).digest('hex')
function digest(value: unknown): string {
  if (typeof value !== 'string' || !/^[a-f0-9]{64}$/i.test(value)) throw Error('생성 실행환경 SHA256을 확인하세요.')
  return value.toLowerCase()
}

function unlinked(file: string) {
  for (let current = file; ; current = path.dirname(current)) {
    if (lstatSync(current).isSymbolicLink()) throw Error('생성 실행환경에 연결 경로를 사용할 수 없습니다.')
    if (path.dirname(current) === current) break
  }
  return file
}

function ownedFile(root: string, relative: unknown): string {
  if (typeof relative !== 'string' || !relative || /[\\:]/.test(relative) || path.isAbsolute(relative) ||
      path.win32.isAbsolute(relative) || relative.split('/').some(part => ['', '.', '..'].includes(part))) {
    throw Error('생성 실행환경 파일 경로를 확인하세요.')
  }
  const file = unlinked(path.join(root, relative))
  const resolved = realpathSync(file)
  if (!lstatSync(file).isFile() || !resolved.startsWith(root + path.sep)) throw Error('생성 실행환경 파일 경계를 확인하세요.')
  return file
}

/** Startup checks only pinned metadata and small critical identities, never GPU imports. */
export function validateGenerationRuntime(runtimeRoot: string, manifestSha256: string): GenerationRuntimeContext {
  const root = realpathSync(unlinked(path.resolve(runtimeRoot)))
  if (!lstatSync(root).isDirectory()) throw Error('공통 생성 실행환경 폴더를 확인하세요.')
  const identity = ownedFile(root, 'generation-runtime.json')
  const pinned = digest(manifestSha256)
  if (hash(identity) !== pinned) throw Error('생성 실행환경 선언 파일이 변경됐습니다.')
  const manifest = JSON.parse(readFileSync(identity, 'utf8').replace(/^\uFEFF/, '')) as Record<string, unknown>
  const required = { schema_version: 1, runtime_id: 'cp313-torch210-cu130-v1', python_version: '3.13.18',
    python_abi: 'cp313', platform: 'win_amd64', python_executable: 'python.exe' }
  if (!manifest || Object.entries(required).some(([key, value]) => manifest[key] !== value)) {
    throw Error('생성 실행환경 ID·Python 버전·ABI가 맞지 않습니다.')
  }
  const identities = manifest.identity_files
  if (!identities || typeof identities !== 'object' || Array.isArray(identities) ||
      !['python.exe', 'python313.dll', 'python313.zip', 'python313._pth'].every(name => Object.hasOwn(identities, name))) {
    throw Error('생성 실행환경 필수 신원 파일이 없습니다.')
  }
  for (const [relative, sha256] of Object.entries(identities)) {
    if (hash(ownedFile(root, relative)) !== digest(sha256)) throw Error('생성 실행환경 신원 파일이 변경됐습니다.')
  }
  const inventory = manifest.inventory as { path?: unknown; sha256?: unknown } | null
  if (!inventory || inventory.path !== 'FILES.sha256' || hash(ownedFile(root, inventory.path)) !== digest(inventory.sha256)) {
    throw Error('생성 실행환경 파일 목록이 변경됐습니다.')
  }
  return { mode: 'common', python_executable: ownedFile(root, manifest.python_executable), runtime_root: root,
    identity_path: identity, identity_sha256: pinned }
}

/** Explicit package configuration is the sole common-runtime opt-in. Errors never fall back. */
export function selectGenerationRuntime(configurationPath: string, legacyPython: string): GenerationRuntimeContext {
  const legacy: GenerationRuntimeContext = { mode: 'legacy', python_executable: legacyPython,
    runtime_root: null, identity_path: null, identity_sha256: null }
  if (!existsSync(configurationPath)) return legacy
  const config = JSON.parse(readFileSync(configurationPath, 'utf8').replace(/^\uFEFF/, '')) as Record<string, unknown> | null
  if (!config || config.schema_version !== 1) throw Error('Genesis 실행 연결 정보가 올바르지 않습니다.')
  if (config.generation_runtime_root === undefined && config.generation_runtime_sha256 === undefined) return legacy
  if (typeof config.generation_runtime_root !== 'string' || !config.generation_runtime_root.trim() ||
      typeof config.generation_runtime_sha256 !== 'string') throw Error('공통 생성 실행환경 경로와 SHA256을 함께 설정하세요.')
  return validateGenerationRuntime(path.resolve(path.dirname(configurationPath), config.generation_runtime_root), config.generation_runtime_sha256)
}
