function headerValue(headers, name) {
  if (!headers) return ''
  if (typeof headers.get === 'function') return headers.get(name) || ''
  const target = name.toLowerCase()
  for (const key of Object.keys(headers)) {
    if (key.toLowerCase() === target) return headers[key] || ''
  }
  return ''
}

function parseFilename(disposition, fallback) {
  if (!disposition) return fallback
  const utf8 = /filename\*\s*=\s*(?:UTF-8'')?([^;]+)/i.exec(disposition)
  if (utf8) {
    let value = utf8[1].trim()
    if ((value.startsWith('"') && value.endsWith('"')) || (value.startsWith("'") && value.endsWith("'"))) {
      value = value.slice(1, -1)
    }
    try {
      return decodeURIComponent(value) || fallback
    } catch {
      return value || fallback
    }
  }
  const plain = /filename\s*=\s*"?([^";]+)"?/i.exec(disposition)
  if (!plain) return fallback
  let value = plain[1].trim()
  try {
    value = decodeURIComponent(value)
  } catch {
    /* keep raw header value */
  }
  return value || fallback
}

export function saveBlob(response, fallbackName = 'export.xlsx') {
  if (!response) return
  const payload = response.data !== undefined ? response.data : response
  const blob = payload instanceof Blob ? payload : new Blob([payload])
  const filename = parseFilename(headerValue(response.headers, 'content-disposition'), fallbackName)
  const navigatorRef = typeof window !== 'undefined' ? window.navigator || {} : {}

  // 兼容旧版 IE / Edge 的原生保存接口
  if (typeof navigatorRef.msSaveOrOpenBlob === 'function') {
    navigatorRef.msSaveOrOpenBlob(blob, filename)
    return
  }

  const urlApi = typeof window !== 'undefined' ? window.URL || window.webkitURL : null
  if (!urlApi || typeof urlApi.createObjectURL !== 'function') {
    throw new Error('当前浏览器不支持文件下载，请升级浏览器后重试')
  }
  const url = urlApi.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  link.style.display = 'none'
  link.rel = 'noopener'
  try {
    document.body.appendChild(link)
    if (typeof link.click === 'function') {
      link.click()
    } else {
      const event = document.createEvent('MouseEvents')
      event.initEvent('click', true, true)
      link.dispatchEvent(event)
    }
  } finally {
    if (link.parentNode) link.parentNode.removeChild(link)
    setTimeout(() => {
      try {
        urlApi.revokeObjectURL(url)
      } catch {
        /* ignore */
      }
    }, 1500)
  }
}
