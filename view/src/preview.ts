/// <reference types="vite/client" />

/**
 * 解析预览上下文（task_id + 签名参数），并拼出 PDF 流式地址。
 * 页面有两种打开方式，解析逻辑兼容两者：
 * - 生产：gateway /preview/{task_id}?expires=&sign= 验签后原样返回本页，
 *         task_id 从路径解析，签名参数在 query
 * - dev（vite 直接服务 /preview.html）：task_id、expires、sign 全在 query
 * - 兜底：?stream= 直接给流式地址（手动调试用，优先级最高）
 */
export interface PreviewContext {
  taskId: string
  expires: string
  sign: string
  streamUrl: string
}

export function resolvePreviewContext(): PreviewContext {
  // 手动调试兜底：显式给了 ?stream= 就直接用
  const explicit = new URLSearchParams(window.location.search).get('stream')
  if (explicit) {
    return { taskId: '', expires: '', sign: '', streamUrl: explicit }
  }

  const q = new URLSearchParams(window.location.search)
  let taskId = q.get('task_id') ?? ''
  if (!taskId) {
    // 生产形态：/preview/{task_id}
    const m = window.location.pathname.match(/\/preview\/([^/]+)/)
    if (m) taskId = m[1]
  }
  const expires = q.get('expires') ?? ''
  const sign = q.get('sign') ?? ''

  // 复用与预览页相同的签名串拼流式地址（与 gateway preview_page 原注入逻辑一致）；
  // 同源相对路径：dev 下由 vite proxy 转发，生产下 gateway 同源托管
  const streamUrl =
    taskId && expires && sign
      ? `/api/doc/files/${taskId}?expires=${expires}&sign=${sign}`
      : ''
  return { taskId, expires, sign, streamUrl }
}
