export const BASE = import.meta.env.VITE_API_URL ?? 'http://localhost:8500'
export const LOGIN_PATH = '/finsight_ai_luxury_authentication_experience'

export const getToken = () => localStorage.getItem('token')
export const setToken = (token: string) => localStorage.setItem('token', token)
export const clearToken = () => localStorage.removeItem('token')

export function getCurrentUser(): { name: string; role: string; initials: string } {
  const token = getToken()
  if (!token) return { name: 'Guest', role: 'Not signed in', initials: 'G' }
  try {
    const payload = JSON.parse(atob(token.split('.')[1])) as {
      name?: string
      email?: string
      sub?: string
      role?: string
    }
    const rawName = payload.name || payload.email || payload.sub || 'User'
    const name = rawName.includes('@') ? rawName.split('@')[0] : rawName
    const initials = name
      .split(/[\s._-]+/)
      .filter(Boolean)
      .slice(0, 2)
      .map((part) => part[0]?.toUpperCase() ?? '')
      .join('') || 'U'
    return { name, role: payload.role || 'User', initials }
  } catch {
    return { name: 'User', role: 'Signed in', initials: 'U' }
  }
}

export async function api<T>(path: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers)
  const token = getToken()
  if (token) headers.set('Authorization', `Bearer ${token}`)
  if (options.body && !(options.body instanceof FormData)) {
    headers.set('Content-Type', 'application/json')
  }

  const response = await fetch(`${BASE}${path}`, { ...options, headers })
  if (response.status === 401 && !path.startsWith('/api/auth/login')) {
    clearToken()
    window.location.href = LOGIN_PATH
    throw new Error('Session expired')
  }

  if (!response.ok) {
    const body = await response.json().catch(() => null)
    throw new Error(typeof body?.detail === 'string' ? body.detail : 'Request failed')
  }
  return response.json()
}

export async function downloadApi(path: string, filename: string): Promise<void> {
  const headers = new Headers()
  const token = getToken()
  if (token) headers.set('Authorization', `Bearer ${token}`)

  const response = await fetch(`${BASE}${path}`, { headers })
  if (!response.ok) throw new Error('Download failed')

  const blob = await response.blob()
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  link.click()
  URL.revokeObjectURL(url)
}
