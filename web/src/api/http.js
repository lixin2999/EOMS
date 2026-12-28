import axios from 'axios'
import { ElMessage } from 'element-plus'

const BASE = import.meta.env.VITE_API_BASE || '/api/v1'
const PROFILE_KEY = 'eoms_profile'
const CSRF_COOKIE = 'eoms_csrf'

function readCookie(name) {
  if (typeof document === 'undefined' || !document.cookie) return ''
  const target = `${name}=`
  const hit = document.cookie
    .split(';')
    .map((part) => part.trim())
    .find((part) => part.startsWith(target))
  if (!hit) return ''
  try {
    return decodeURIComponent(hit.slice(target.length))
  } catch {
    return hit.slice(target.length)
  }
}

// 令牌不再存 localStorage：access/refresh 由后端写 HttpOnly Cookie，
// 前端只需读 CSRF Token 并在写操作时回传到 X-CSRF-Token 头。
export const tokenStore = {
  get csrf() {
    return readCookie(CSRF_COOKIE)
  },
  clear() {
    try {
      localStorage.removeItem(PROFILE_KEY)
    } catch {
      /* 隐私模式下 localStorage 可能不可用 */
    }
  }
}

const http = axios.create({
  baseURL: BASE,
  timeout: 60000,
  withCredentials: true
})

let refreshing = null
let onUnauthorized = null
let redirectingToLogin = false
let authFailureNotified = false

export function setUnauthorizedHandler(handler) {
  onUnauthorized = handler
}

function redirectToLogin() {
  tokenStore.clear()
  if (redirectingToLogin) return
  redirectingToLogin = true
  if (onUnauthorized) onUnauthorized()
}

function newIdempotencyKey() {
  const cryptoRef = typeof window !== 'undefined' ? window.crypto : undefined
  if (cryptoRef && typeof cryptoRef.randomUUID === 'function') {
    try {
      return cryptoRef.randomUUID()
    } catch {
      /* 继续使用兜底生成 */
    }
  }
  if (cryptoRef && typeof cryptoRef.getRandomValues === 'function') {
    try {
      const bytes = new Uint8Array(16)
      cryptoRef.getRandomValues(bytes)
      return Array.from(bytes, (value) => value.toString(16).padStart(2, '0')).join('')
    } catch {
      /* 继续使用兜底生成 */
    }
  }
  return `${Date.now()}-${Math.random().toString(16).slice(2)}`
}

function readHeader(headers, name) {
  if (!headers) return ''
  if (typeof headers.get === 'function') return headers.get(name) || ''
  const target = name.toLowerCase()
  for (const key of Object.keys(headers)) {
    if (key.toLowerCase() === target) return headers[key] || ''
  }
  return ''
}

function setHeaderIfAbsent(headers, name, value) {
  if (!readHeader(headers, name)) headers[name] = value
}

http.interceptors.request.use((config) => {
  const method = (config.method || '').toLowerCase()
  if (['post', 'put', 'delete', 'patch'].includes(method)) {
    if (!config.headers) config.headers = {}
    const csrf = tokenStore.csrf
    if (csrf) setHeaderIfAbsent(config.headers, 'X-CSRF-Token', csrf)
    if (!config.url?.startsWith('/auth/')) {
      setHeaderIfAbsent(config.headers, 'Idempotency-Key', newIdempotencyKey())
    }
  }
  return config
})

function fieldMessage(data) {
  if (Array.isArray(data) && data.length) {
    return data
      .map((item) => `${item?.field || ''} ${item?.msg || ''}`.trim())
      .filter(Boolean)
      .join('；')
  }
  return ''
}

function readBlobText(blob) {
  if (typeof blob.text === 'function') return blob.text()
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result || ''))
    reader.onerror = () => reject(reader.error)
    reader.readAsText(blob)
  })
}

async function normalizeErrorBody(data) {
  if (data && typeof data === 'object' && !(typeof Blob !== 'undefined' && data instanceof Blob)) {
    return data
  }
  if (typeof Blob !== 'undefined' && data instanceof Blob) {
    try {
      const text = await readBlobText(data)
      if (!text) return {}
      const parsed = JSON.parse(text)
      return parsed && typeof parsed === 'object' ? parsed : {}
    } catch {
      return {}
    }
  }
  return {}
}

http.interceptors.response.use(
  (response) => {
    redirectingToLogin = false
    authFailureNotified = false
    if (response.config?.responseType === 'blob') return response
    const body = response.data
    if (body && typeof body === 'object' && 'code' in body) {
      if (body.code === 0) return body.data
      const message = body.msg || '请求失败'
      ElMessage.error(fieldMessage(body.data) || message)
      return Promise.reject(Object.assign(new Error(message), { code: body.code, data: body.data }))
    }
    return body
  },
  async (error) => {
    if (axios.isCancel?.(error) || error?.code === 'ERR_CANCELED') {
      return Promise.reject(error)
    }
    const response = error?.response
    const config = error?.config || {}
    if (!response) {
      const timeout = error?.code === 'ECONNABORTED' || error?.code === 'ETIMEDOUT'
      ElMessage.error(timeout ? '请求超时，请稍后重试' : '网络异常，请检查服务是否可用')
      return Promise.reject(error)
    }
    const body = await normalizeErrorBody(response.data)
    const message =
      body.msg || fieldMessage(body.data) || `请求失败（${response.status}）`
    const url = config.url || ''

    if (response.status === 401 && !config.__retried && !url.includes('/auth/')) {
      config.__retried = true
      try {
        await refreshAccess()
        return http.request(config)
      } catch (refreshError) {
        const refreshStatus = refreshError?.response?.status
        if (refreshStatus === 401 || refreshError?.code === 'SESSION_EXPIRED') {
          redirectToLogin()
          if (!authFailureNotified) {
            authFailureNotified = true
            ElMessage.warning('登录已过期，请重新登录')
          }
        } else if (!authFailureNotified) {
          // 422/5xx/网络异常不等于登录过期，保留当前会话并允许后续请求重试。
          authFailureNotified = true
          ElMessage.error('会话刷新失败，请稍后重试')
        }
        return Promise.reject(refreshError)
      }
    }

    if (response.status === 401) {
      // 登录凭证错误由登录页展示后端文案；其他接口的 401 仍按会话过期处理。
      if (url === '/auth/login' || url.endsWith('/auth/login')) {
        ElMessage.error(message)
      } else if (!url.includes('/auth/')) {
        redirectToLogin()
      } else {
        ElMessage.error(message)
      }
    } else if (response.status === 403 && String(message).includes('初始密码')) {
      window.location.hash = '#/change-password'
    } else {
      ElMessage.error(message)
    }
    return Promise.reject(
      Object.assign(new Error(message), {
        code: body.code,
        data: body.data,
        status: response.status
      })
    )
  }
)

async function refreshAccess() {
  if (refreshing) return refreshing
  refreshing = (async () => {
    // refresh token 在 HttpOnly Cookie 中；发送空 JSON 对象以满足后端 DTO，写操作带 CSRF 头。
    const csrf = tokenStore.csrf
    const headers = {}
    if (csrf) headers['X-CSRF-Token'] = csrf
    const resp = await axios.post(
      `${BASE}/auth/refresh`,
      {},
      {
        timeout: 15000,
        withCredentials: true,
        headers
      }
    )
    const body = resp.data
    if (!body || body.code !== 0) {
      const failure = new Error(body?.msg || 'refresh failed')
      if (body?.code === 401 || responseStatusIsUnauthorized(body?.code)) {
        failure.code = 'SESSION_EXPIRED'
      }
      throw failure
    }
    return body.data
  })()
  try {
    return await refreshing
  } finally {
    refreshing = null
  }
}

function responseStatusIsUnauthorized(code) {
  return code === 1001 || code === 401
}

export function rawGet(url, params) {
  return http.get(url, { params, responseType: 'blob' })
}

export const api = {
  get: (url, params) => http.get(url, { params }),
  post: (url, data, config) => http.post(url, data, config),
  put: (url, data, config) => http.put(url, data, config),
  del: (url, params) => http.delete(url, { params }),
  upload: (url, formData, onProgress) =>
    http.post(url, formData, {
      timeout: 120000,
      onUploadProgress: (event) => {
        if (onProgress && event.total) onProgress(Math.round((event.loaded / event.total) * 100))
      }
    })
}
