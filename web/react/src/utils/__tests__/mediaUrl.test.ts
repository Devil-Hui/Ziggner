import { describe, it, expect } from 'vitest'
import { resolveMediaUrl, optionalMediaUrl } from '../mediaUrl'

// The resolver is the single owner of media URL rewriting for ~15 call sites
// across admin, cart, catalog, product and chat. These assertions lock the
// behaviors that depend on it:
//
//  1. A relative /media/... path from the backend must become an absolute API URL.
//     (Frontend static assets are on Cloudflare Pages, which does not proxy /media/.)
//  2. A loopback address stored in dev must be rewritten to the API origin,
//     because a public browser cannot reach 127.0.0.1.
//  3. An already-absolute URL must be left untouched.
//
// Regression source: these behaviors were previously split between api/chat.ts
// and utils/mediaUrl.ts, so an edit to one file could silently change another.

describe('resolveMediaUrl', () => {
  it('returns null for empty input', () => {
    expect(resolveMediaUrl(null)).toBeNull()
    expect(resolveMediaUrl(undefined)).toBeNull()
    expect(resolveMediaUrl('')).toBeNull()
    expect(resolveMediaUrl('   ')).toBeNull()
  })

  it('rewrites a relative /media/ path to an absolute API URL', () => {
    // With VITE_API_URL unset the app falls back to window.location.origin.
    const resolved = resolveMediaUrl('/media/products/a.webp')
    expect(resolved).not.toBeNull()
    expect(resolved!.startsWith('http')).toBe(true)
    expect(resolved!.endsWith('/media/products/a.webp')).toBe(true)
  })

  it('rewrites a loopback origin to the API origin', () => {
    const resolved = resolveMediaUrl('http://127.0.0.1:8000/media/x.webp')
    expect(resolved).not.toContain('127.0.0.1')
    expect(resolved).toMatch(/^https?:\/\//)
    expect(resolved!.endsWith('/media/x.webp')).toBe(true)
  })

  it('rewrites a localhost URL with a port to the API origin', () => {
    // In jsdom the API origin falls back to window.location.origin
    // (http://localhost:3000), so the host stays localhost but the port and
    // the /media path are preserved. What matters is that the dev port of the
    // stored value (8001) is not carried into the served URL.
    const resolved = resolveMediaUrl('http://localhost:8001/media/y.webp')
    expect(resolved).not.toContain(':8001')
    expect(resolved!.endsWith('/media/y.webp')).toBe(true)
  })

  it('leaves an absolute public URL untouched', () => {
    const url = 'https://cdn.ziggner.com/assets/pic.webp'
    expect(resolveMediaUrl(url)).toBe(url)
  })

  it('treats a protocol-relative URL as a relative path', () => {
    // Starts with '/', so the resolver prefixes the API origin. This is the
    // documented behavior of the single implementation; the assertion pins it
    // so a future change to the rule is a visible test failure.
    const url = '//cdn.example.com/pic.webp'
    const resolved = resolveMediaUrl(url)
    expect(resolved!.endsWith('/cdn.example.com/pic.webp')).toBe(true)
  })
})

describe('optionalMediaUrl', () => {
  it('maps empty values to undefined so callers can skip rendering', () => {
    expect(optionalMediaUrl(null)).toBeUndefined()
    expect(optionalMediaUrl(undefined)).toBeUndefined()
    expect(optionalMediaUrl('')).toBeUndefined()
  })

  it('returns a resolvable string for a usable value', () => {
    const out = optionalMediaUrl('/media/pic.webp')
    expect(typeof out).toBe('string')
    expect(out!.endsWith('/media/pic.webp')).toBe(true)
  })
})
