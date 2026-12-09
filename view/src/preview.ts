/// <reference types="vite/client" />

declare global {
  interface Window {
    /** gateway 的 /preview/{task_id} 注入的 PDF 流式地址（替换自 {{STREAM_URL}} 占位符） */
    STREAM_URL?: string
  }
}

/**
 * 解析 PDF 流式地址：
 * - 生产（gateway 渲染本页）：window.STREAM_URL 已被替换为带签名的真实地址
 * - 本地 dev（vite 直接服务本页）：占位符原样保留，回退到 ?stream= 查询参数
 *   （/api 已在 vite.config.ts 代理到本地 gateway:8094）
 */
export function resolveStreamUrl(): string {
  const injected = window.STREAM_URL
  if (injected && !injected.includes('{{')) {
    return injected
  }
  return new URLSearchParams(window.location.search).get('stream') ?? ''
}
