import { describe, it, expect } from 'vitest'
import { Business } from '@/theme/business'
import { routes } from '@/router'

const TONES = new Set(['neutral', 'info', 'success', 'warning', 'danger', 'purple'])

describe('business status mappings', () => {
  for (const [group, mapping] of Object.entries(Business)) {
    it(`${group} maps every status to a valid tone`, () => {
      for (const [status, tone] of Object.entries(mapping as Record<string, string>)) {
        expect(TONES.has(tone), `${group}.${status} -> ${tone}`).toBe(true)
      }
    })
  }
})

describe('route boundaries', () => {
  const adminShell = routes.find(route => route.path === '/admin')

  it('has exactly one protected admin shell', () => {
    expect(adminShell).toBeDefined()
    expect(routes.filter(route => route.path?.startsWith('/admin'))).toHaveLength(2)
  })

  it('keeps every admin child under the protected shell', () => {
    expect(adminShell?.children?.length).toBeGreaterThan(10)
    for (const child of adminShell?.children ?? []) {
      expect(child.element, `missing element for ${child.path ?? 'index'}`).toBeDefined()
      expect((child.path ?? '').startsWith('..')).toBe(false)
    }
  })

  it('does not expose admin pages outside the protected shell', () => {
    const leaked = routes
      .filter(route => route.path !== '/admin' && route.path !== '/admin/login')
      .filter(route => route.path?.startsWith('/admin'))
    expect(leaked).toEqual([])
  })
})
