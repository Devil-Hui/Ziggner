import { BASE_URL } from '../api/request'

/**
 * 统一媒体 URL 解析（商品图 / 聊天附件 / 品牌 Logo 的唯一入口）。
 *
 * 后端存的是相对路径（/media/...）或开发期的回环地址；前端静态资源托管在
 * Cloudflare Pages，不代理 /media/，回环地址公网也访问不到。因此统一改写为
 * API 域名绝对地址（修复「图片/视频无法显示」）。
 *
 * 归属说明：此函数曾放在 api/chat.ts，被 admin/cart/catalog/product 等 15 处
 * 跨域 import。现移到 utils/mediaUrl.ts 作为唯一所有者。
 */

/** 媒体资源基础域名：优先用 API 域名（后端同源托管 /media/），开发态回退到前端域名 */
function apiOrigin(): string {
  if (BASE_URL.startsWith('http')) {
    try { return new URL(BASE_URL).origin } catch { /* fallthrough */ }
  }
  return window.location.origin
}

/**
 * 1. 回环地址（127.0.0.1 / localhost）→ 替换为 API 域名
 * 2. 相对路径（/media/...）→ 拼接为后端绝对 URL
 * 3. 已是绝对 URL → 原样返回
 */
export function resolveMediaUrl(url: string | null | undefined): string | null {
  if (!url) return null
  const trimmed = url.trim()
  if (!trimmed) return null
  // 回环地址 → API 域名
  if (/^https?:\/\/(127\.0\.0\.1|localhost)(:\d+)?/i.test(trimmed)) {
    return trimmed.replace(/^https?:\/\/(127\.0\.0\.1|localhost)(:\d+)?/i, apiOrigin())
  }
  // 相对路径（/media/... 等）→ 后端绝对 URL
  if (trimmed.startsWith('/')) {
    return `${apiOrigin()}${trimmed}`
  }
  return trimmed
}

/**
 * 统一商品图片 URL 解析，返回可安全渲染的 src。
 * - 空值 → undefined（不渲染）
 * - 回环地址 / 相对路径 → 解析为后端绝对 URL
 */
export function optionalMediaUrl(value: string | null | undefined): string | undefined {
  return resolveMediaUrl(value) || undefined
}
