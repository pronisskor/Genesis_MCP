import type { BrowserWindow } from 'electron'
import fs from 'node:fs'
import path from 'node:path'
import type { Theme } from './appearance.js'

function bundledLogo(appRoot: string): string | undefined {
  try {
    const directory = path.join(appRoot, 'dist', 'assets')
    const name = fs.readdirSync(directory).find(value => /^genesis-logo-[\w-]+\.png$/.test(value))
    if (name) return 'data:image/png;base64,' + fs.readFileSync(path.join(directory, name)).toString('base64')
  } catch { /* The text brand remains available when developing before the first build. */ }
}

type StartupPhase = 'preparing' | 'updating'

export function startupHtml(theme: Theme, logo?: string, language: 'ko' | 'en' = 'ko', phase: StartupPhase = 'preparing'): string {
  const dark = theme === 'dark', en = language === 'en'
  const preparing = phase === 'updating'
    ? (en ? 'Applying the Genesis update' : 'Genesis 업데이트 적용 중')
    : (en ? 'Preparing Genesis' : 'Genesis를 준비하고 있습니다')
  const hint = phase === 'updating'
    ? (en ? 'Genesis will reopen when the update finishes.' : '업데이트가 끝나면 Genesis가 자동으로 열립니다.')
    : (en ? 'Please wait a moment.' : '잠시만 기다려 주세요.')
  const image = logo && /^data:image\/png;base64,[A-Za-z0-9+/=]+$/.test(logo)
    ? `<svg viewBox="260 160 760 760" aria-hidden="true"><image href="${logo}" width="1254" height="1254"/></svg>` : ''
  return `<!doctype html><html lang="${en ? 'en' : 'ko'}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'"><title>Genesis</title><style>
  :root{color-scheme:${dark ? 'dark' : 'light'}}*{box-sizing:border-box}body{margin:0;background:${dark ? '#151821' : '#f7f8fc'};color:${dark ? '#edf2fb' : '#24304a'};font-family:system-ui,'Segoe UI',sans-serif;min-height:100vh;display:grid;place-items:center}.startup{display:flex;flex-direction:column;align-items:center;text-align:center;padding:40px;gap:15px}svg{width:86px;height:86px}h1{font-size:27px;letter-spacing:-.5px;margin:0 0 16px}p{margin:0;font-size:15px}.hint{font-size:13px;opacity:.65}.spinner{width:27px;height:27px;border:3px solid ${dark ? '#34405a' : '#d7deeb'};border-top-color:#238cfa;border-radius:50%;animation:turn .9s linear infinite;margin-bottom:7px}@keyframes turn{to{transform:rotate(360deg)}}@media(prefers-reduced-motion:reduce){.spinner{animation:none}}
  </style></head><body><main class="startup" data-genesis-startup="${phase}">${image}<h1>Genesis</h1><div class="spinner" role="progressbar" aria-label="${preparing}"></div><p role="status">${preparing}</p><p class="hint">${hint}</p></main></body></html>`
}

export async function showStartup(window: BrowserWindow, appRoot: string, theme: Theme, language: 'ko' | 'en' = 'ko', phase: StartupPhase = 'preparing') {
  try {
    await window.loadURL('data:text/html;charset=utf-8,' + encodeURIComponent(startupHtml(theme, bundledLogo(appRoot), language, phase)))
  } catch {
    if (!window.isDestroyed()) throw new Error(language === 'en' ? 'Could not open the Genesis startup screen.' : 'Genesis 시작 화면을 열지 못했습니다.')
    return
  }
  if (!window.isDestroyed()) window.show()
}
