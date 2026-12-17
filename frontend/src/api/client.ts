export type ApiResult<T> = T

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    headers: { 'Content-Type': 'application/json', ...(init?.headers || {}) },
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

export function health() {
  return request<any>('/api/health')
}
