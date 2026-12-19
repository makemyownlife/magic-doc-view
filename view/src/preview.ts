/// <reference types="vite/client" />

/**
 * 解析预览上下文，页面有三种打开方式（优先级从高到低）：
 * - stream：?stream=<流式地址> 直接给 PDF 地址（手动调试兜底）
 * - onestop：?url=<文件地址> 一站式 —— 页面自建任务并轮询（AJAX），loading 后
 *            原地渲染 PDF，地址栏全程不变（业务系统嵌入 / 首页演示都走这条）
 * - signed：?task_id=&expires=&sign=（dev 调试）或生产 gateway /preview/{task_id}
 *           验签后原样返回本页，task_id 从路径解析，签名参数在 query
 */
import { API_BASE } from './utils/preview-api'

export type PreviewMode = 'stream' | 'onestop' | 'signed'

export interface PreviewContext {
  mode: PreviewMode
  taskId: string
  expires: string
  sign: string
  /** mode=signed / stream 时可直接使用的流式地址；onestop 为空（任务建好后拼出） */
  streamUrl: string
  /** mode=onestop 时的源文件地址，其余模式为空 */
  fileUrl: string
  /** 渲染方式提示（gateway 随 preview_url 附带的 ext 参数）：
   *  'html'/'ofd'/'xlsx' 走 iframe（直嵌地址或本地阅读器），空走 pdf.js viewer */
  fileExt: string
}

export function resolvePreviewContext(): PreviewContext {
  const q = new URLSearchParams(window.location.search)

  // 手动调试兜底：显式给了 ?stream= 就直接用（ext 可手动指定产物类型）
  const explicit = q.get('stream')
  if (explicit) {
    const fileExt = q.get('ext') ?? ''
    return { mode: 'stream', taskId: '', expires: '', sign: '', streamUrl: explicit, fileUrl: '', fileExt }
  }

  // 一站式模式：?url=<文件地址>（产物类型由任务响应里的 preview_url 携带，此处未知）
  const fileUrl = q.get('url')
  if (fileUrl) {
    return { mode: 'onestop', taskId: '', expires: '', sign: '', streamUrl: '', fileUrl, fileExt: '' }
  }

  // 签名模式
  let taskId = q.get('task_id') ?? ''
  if (!taskId) {
    // 生产形态：/preview/{task_id}
    const m = window.location.pathname.match(/\/preview\/([^/]+)/)
    if (m) taskId = m[1]
  }
  const expires = q.get('expires') ?? ''
  const sign = q.get('sign') ?? ''

  // 复用与预览页相同的签名串拼流式地址（与 gateway preview_page 原注入逻辑一致）；
  // 默认同源相对路径：dev 下由 vite proxy 转发，生产下 gateway 同源托管；
  // 配置了 VITE_API_BASE（页面直连 gateway）时带上该前缀
  const streamUrl =
    taskId && expires && sign
      ? `${API_BASE}/api/doc/files/${taskId}?expires=${expires}&sign=${sign}`
      : ''
  // gateway 签发 preview_url 时对 xls/xlsx 追加 &ext=html（仅渲染提示，不参与验签）
  const fileExt = q.get('ext') ?? ''
  return { mode: 'signed', taskId, expires, sign, streamUrl, fileUrl: '', fileExt }
}
