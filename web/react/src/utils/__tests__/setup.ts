// vitest setup for the Ziggner frontend test suite.
// Mirrors the browser environment the app relies on (window.location, import.meta.env).
import { beforeEach, vi } from 'vitest'

// App code reads import.meta.env.VITE_API_URL; default to the same-origin
// relative base the production build uses when the variable is absent.
if (!import.meta.env.VITE_API_URL) {
  import.meta.env.VITE_API_URL = '/api/v1'
}

beforeEach(() => {
  // jsdom starts at http://localhost:3000 by default; the resolver's
  // same-origin fallback depends on window.location.origin being stable.
  vi.stubGlobal('location', {
    origin: 'http://localhost:3000',
    href: 'http://localhost:3000/',
  })
})
