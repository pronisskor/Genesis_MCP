import type { Theme } from './client'

function apply(theme: Theme): Theme {
  document.documentElement.dataset.theme = theme
  document.documentElement.style.colorScheme = theme
  return theme
}
export async function loadTheme(): Promise<Theme> {
  try {
    const value = window.genesis ? await window.genesis.theme() : localStorage.getItem('genesis-theme')
    return apply(value === 'dark' ? 'dark' : 'light')
  } catch { return apply('light') }
}
export async function saveTheme(theme: Theme): Promise<Theme> {
  if (window.genesis) return apply(await window.genesis.setTheme(theme))
  localStorage.setItem('genesis-theme', theme)
  return apply(theme)
}
