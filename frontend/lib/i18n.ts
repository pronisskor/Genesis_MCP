import {videoModelStrings} from './video-model-strings'
import { useState, useSyncExternalStore } from 'react'
import { cutEditStrings } from './cut-edit-strings'
import { uiStrings } from './ui-strings'
import { appPreferencesStrings } from './app-preferences-strings'
import { generationObservabilityStrings } from './generation-observability-strings'
import {continuationStrings} from './continuation-strings'
import {operationStrings} from './operation-strings'

export type Language = 'ko' | 'en'
type Params = Record<string, string | number | null | undefined>
const strings: Record<string, string> = { ...uiStrings, ...appPreferencesStrings, ...cutEditStrings, ...generationObservabilityStrings, ...continuationStrings, ...videoModelStrings,...operationStrings }
let language: Language = 'ko'
const listeners = new Set<() => void>()

export function getLanguage(): Language { return language }
export function subscribeLanguage(listener: () => void) {
  listeners.add(listener)
  return () => { listeners.delete(listener) }
}
export function setLanguage(value: Language) {
  if ((value !== 'ko' && value !== 'en') || value === language) return
  language = value
  for (const listener of listeners) listener()
}
export function useLanguage(): Language {
  return useSyncExternalStore(subscribeLanguage, getLanguage, getLanguage)
}
export function t(korean: string, params?: Params): string {
  const text = language === 'en' ? strings[korean] ?? korean : korean
  if (!params) return text
  return text.replace(/\{([\w]+)\}/g, (placeholder, key: string) =>
    Object.prototype.hasOwnProperty.call(params, key) ? String(params[key]) : placeholder)
}

// Keep app-owned messages as keys until render. Raw provider errors remain
// strings, so switching languages can never rewrite conversation/error output.
export type UiText = string | { key: string; params?: Params }
export function uiText(key: string, params?: Params): UiText { return { key, params } }
export function displayText(value: UiText): string { return typeof value === 'string' ? value : t(value.key, value.params) }
export class UiError extends Error {
  key: string
  params?: Params
  constructor(key: string, params?: Params) { super(key); this.key = key; this.params = params }
}
export function errorText(error: unknown): UiText {
  if(error&&typeof error==='object'&&'reportedGlobally' in error&&error.reportedGlobally===true)return ''
  if (error instanceof UiError) return uiText(error.key, error.params)
  return error instanceof Error ? error.message : String(error)
}
export function useUiMessage() {
  useLanguage()
  const [value, setValue] = useState<UiText>('')
  return [displayText(value), setValue] as const
}
