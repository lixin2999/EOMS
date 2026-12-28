/* 旧版浏览器基础能力兜底，需在应用入口最早引入。 */
if (typeof Promise !== 'undefined' && typeof Promise.allSettled !== 'function') {
  Promise.allSettled = function allSettled(promises) {
    const list = Array.from(promises || [])
    return Promise.all(
      list.map((item) =>
        Promise.resolve(item).then(
          (value) => ({ status: 'fulfilled', value }),
          (reason) => ({ status: 'rejected', reason })
        )
      )
    )
  }
}

if (typeof Promise !== 'undefined' && typeof Promise.finally !== 'function') {
  Promise.prototype.finally = function finallyPolyfill(callback) {
    const P = this.constructor || Promise
    return this.then(
      (value) => P.resolve(callback()).then(() => value),
      (reason) =>
        P.resolve(callback()).then(() => {
          throw reason
        })
    )
  }
}

if (typeof Object.fromEntries !== 'function') {
  Object.fromEntries = function fromEntries(entries) {
    const result = {}
    const list = entries && typeof entries[Symbol.iterator] === 'function' ? entries : Object.entries(entries || {})
    for (const entry of list) {
      const pair = Array.from(entry)
      result[pair[0]] = pair[1]
    }
    return result
  }
}

if (typeof Array.prototype.flat !== 'function') {
  Array.prototype.flat = function flat(depth) {
    const level = depth === undefined ? 1 : Number(depth)
    const result = []
    const walk = (items, currentDepth) => {
      for (let index = 0; index < items.length; index += 1) {
        const item = items[index]
        if (Array.isArray(item) && currentDepth > 0) {
          walk(item, currentDepth - 1)
        } else {
          result.push(item)
        }
      }
    }
    walk(this, Number.isFinite(level) ? level : 1)
    return result
  }
}

if (typeof String.prototype.padStart !== 'function') {
  String.prototype.padStart = function padStart(targetLength, padString) {
    const target = Number(targetLength) || 0
    let fill = padString === undefined ? ' ' : String(padString)
    if (!fill) fill = ' '
    const value = String(this)
    if (value.length >= target) return value
    let prefix = ''
    while (prefix.length < target - value.length) prefix += fill
    return prefix.slice(0, target - value.length) + value
  }
}
