import { describe, it, expect } from 'vitest'
import { packs } from '@/i18n'

const leaves = (obj: Record<string, unknown>, prefix = ''): string[] => {
  return Object.entries(obj).flatMap(([key, value]) => {
    const path = prefix ? `${prefix}.${key}` : key
    if (value !== null && typeof value === 'object' && !Array.isArray(value)) {
      return leaves(value as Record<string, unknown>, path)
    }
    return typeof value === 'string' ? [path] : []
  })
}

const resolve = (obj: Record<string, unknown>, path: string): string => {
  let cur: unknown = obj
  for (const key of path.split('.')) {
    if (cur === null || typeof cur !== 'object') return path
    cur = (cur as Record<string, unknown>)[key]
  }
  return typeof cur === 'string' ? cur : path
}

const [referenceLang, referencePack] = Object.entries(packs)[0]
const referenceKeys = leaves(referencePack as unknown as Record<string, unknown>)

describe('i18n locale packs', () => {
  it('has a non-trivial key set', () => {
    expect(referenceKeys.length).toBeGreaterThan(100)
  })

  for (const [lang, pack] of Object.entries(packs)) {
    it(`${lang} resolves every reference key`, () => {
      const bad = referenceKeys.filter(key => resolve(pack as unknown as Record<string, unknown>, key) === key)
      expect(bad, `unresolved in ${lang}`).toEqual([])
    })
  }

  it('keeps every locale on the same key set', () => {
    for (const [lang, pack] of Object.entries(packs)) {
      const keys = leaves(pack as unknown as Record<string, unknown>).sort()
      expect(keys, `${lang} key set differs from ${referenceLang}`).toEqual([...referenceKeys].sort())
    }
  })
})
