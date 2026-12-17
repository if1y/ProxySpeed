export type ApiResult<T> = T

const PASSWORD_STORAGE_KEY = 'proxyspeed.access.password.v1'

export function getStoredAccessPassword(): string {
  try {
    return localStorage.getItem(PASSWORD_STORAGE_KEY) || ''
  } catch {
    return ''
  }
}

export function setStoredAccessPassword(password: string): void {
  try {
    if (password) localStorage.setItem(PASSWORD_STORAGE_KEY, password)
    else localStorage.removeItem(PASSWORD_STORAGE_KEY)
  } catch {
    // ignore localStorage errors
  }
}

export async function verifyAccess(password: string): Promise<{ ok: boolean; required: boolean }> {
  const res = await fetch('/api/access/verify', {
    headers: { 'X-Access-Password': password }
  })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(data?.error || `HTTP ${res.status}`)
  return { ok: !!data.ok, required: !!data.required }
}

function accessHeaders(extra?: HeadersInit): HeadersInit {
  const headers = new Headers(extra || {})
  const pwd = getStoredAccessPassword()
  if (pwd) headers.set('X-Access-Password', pwd)
  if (!headers.has('Content-Type')) headers.set('Content-Type', 'application/json')
  return headers
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    headers: accessHeaders(init?.headers),
    ...init
  })
  const text = await res.text()
  let data: any = null
  try {
    data = text ? JSON.parse(text) : null
  } catch {
    throw new Error(`Invalid JSON response (${res.status}): ${text.slice(0, 200)}`)
  }
  if (!res.ok) {
    const msg = data?.error || data?.detail || `HTTP ${res.status}`
    throw new Error(msg)
  }
  return data as T
}

export function getSchemas() {
  return request<any>('/api/schemas')
}

export function parseLink(link: string) {
  return request<any>('/api/parse-link', {
    method: 'POST',
    body: JSON.stringify({ link })
  })
}

export function validateConfig(config: any) {
  return request<any>('/api/validate', {
    method: 'POST',
    body: JSON.stringify({ config })
  })
}

export function generateConfig(config: any) {
  return request<any>('/api/generate-config', {
    method: 'POST',
    body: JSON.stringify({ config })
  })
}

export function runTest(config: any, options: any) {
  return request<any>('/api/test', {
    method: 'POST',
    body: JSON.stringify({ config, options })
  })
}

export async function runTestStream(
  config: any,
  options: any,
  onEvent: (evt: any) => void,
  signal?: AbortSignal
): Promise<void> {
  const res = await fetch('/api/test/stream', {
    method: 'POST',
    headers: accessHeaders(),
    body: JSON.stringify({ config, options }),
    signal,
  })
  if (!res.ok || !res.body) {
    const text = await res.text().catch(() => '')
    throw new Error(text || `HTTP ${res.status}`)
  }
  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  while (true) {
    const { done, value } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    // Parse SSE frames separated by \n\n
    let idx: number
    while ((idx = buffer.indexOf('\n\n')) !== -1) {
      const frame = buffer.slice(0, idx)
      buffer = buffer.slice(idx + 2)
      const lines = frame.split('\n')
      for (const line of lines) {
        if (line.startsWith('data:')) {
          const data = line.slice(5).trimStart()
          if (!data) continue
          try {
            onEvent(JSON.parse(data))
          } catch {
            // ignore malformed frame
          }
        }
      }
    }
  }
  // flush remaining
  const tail = buffer.trim()
  if (tail.startsWith('data:')) {
    const data = tail.slice(5).trim()
    if (data) {
      try { onEvent(JSON.parse(data)) } catch {}
    }
  }
}

export function health() {
  return request<any>('/api/health')
}
