import { useEffect, useState } from 'react'

export function url(route: string, args: Record<string, string | number> = {}) {
  return (
    '/api/' + route + '?' + new URLSearchParams(Object.entries(args).map(([k, v]) => [k, String(v)]))
  )
}
export async function request(path: string, options?: RequestInit) {
  const res = await fetch(path, options)
  const body = await res.json()
  if (!res.ok) throw new Error(body.error || 'Ошибка загрузки')
  return body
}
export const post = (path: string, body?: File) =>
  request(path, { method: 'POST', headers: { 'X-Lens': 'local' }, body })

export function useData<T>(path: string, delay = 0) {
  const [result, set] = useState<{ path: string; data?: T; error?: string }>({ path: '' })
  useEffect(() => {
    if (!path) return
    const controller = new AbortController()
    const timer = setTimeout(
      () =>
        request(path, { signal: controller.signal })
          .then((data) => set({ path, data }))
          .catch((e) => {
            if (!controller.signal.aborted) set({ path, error: e.message })
          }),
      delay,
    )
    return () => {
      clearTimeout(timer)
      controller.abort()
    }
  }, [path, delay])
  return result.path === path ? result : { path }
}
