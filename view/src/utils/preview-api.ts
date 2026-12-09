/**
 * 预览链路的 AJAX 客户端：建任务 + 轮询（首页与预览页共用）。
 *
 * 服务端契约：
 * - POST /api/doc/tasks           创建转码任务
 * - GET  /api/doc/tasks/{task_id} 查询任务状态
 * 两个接口均需调用方签名头（clientId / timestamp / signature，见 simple-sign.ts）；
 * 任务转码失败由 code != 0 承载（msg = 失败原因），code = 0 时 data.status 只剩
 * pending / transcoding 两种在途状态，success 时 data.preview_url 为签发的预览地址。
 */
import { buildSignatureHeaders } from './simple-sign'

// gateway 地址前缀：默认留空（同源相对路径）——
// dev 下由 vite proxy 转发到 gateway；生产下页面由 gateway 托管天然同源。
// 仅当想让页面跨域直连 gateway 时才设置（.env.* 里 VITE_API_BASE=http://...:8094）
export const API_BASE = import.meta.env.VITE_API_BASE || ''

// 调用方签名认证（与 gateway config 的 auth 段对应）
const CLIENT_ID = import.meta.env.VITE_CLIENT_ID || ''
const CLIENT_SECRET = import.meta.env.VITE_CLIENT_SECRET || ''

interface CommonResult<T> { code: number; msg: string; data?: T }
interface CreateTaskData { task_id: string; status: string }
interface TaskData { task_id: string; status: string; preview_url?: string }

/** 创建转码任务，返回 task_id（失败抛 Error，message 为服务端给出的原因） */
export async function createTask(fileUrl: string): Promise<string> {
  const fileName = fileUrl.split('/').pop()?.split('?')[0] || 'document'
  const res = await fetch(`${API_BASE}/api/doc/tasks`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      ...buildSignatureHeaders(CLIENT_ID, CLIENT_SECRET),
    },
    body: JSON.stringify({ file_url: fileUrl, file_name: fileName }),
  }).then(r => r.json() as Promise<CommonResult<CreateTaskData>>)
  if (res.code !== 0 || !res.data) {
    throw new Error(res.msg || `创建任务失败（code=${res.code}）`)
  }
  return res.data.task_id
}

/**
 * 轮询任务直到终态，成功返回签发的 preview_url（失败 / 超时抛 Error）。
 * onStatus：在途状态回调（'pending' / 'transcoding'），调用方可自行决定展示方式
 * （首页展示文案，预览页只转圈不说话）。
 */
export async function pollTask(
  taskId: string,
  onStatus?: (status: string) => void
): Promise<string> {
  const deadline = Date.now() + 5 * 60 * 1000
  while (Date.now() < deadline) {
    await new Promise(r => setTimeout(r, 2000))
    const res = await fetch(`${API_BASE}/api/doc/tasks/${taskId}`, {
      headers: buildSignatureHeaders(CLIENT_ID, CLIENT_SECRET),
    }).then(r => r.json() as Promise<CommonResult<TaskData>>)
    if (res.code !== 0 || !res.data) {
      throw new Error(res.msg || `查询任务失败（code=${res.code}）`)
    }
    const { status, preview_url: previewUrl } = res.data
    if (status === 'success') {
      if (!previewUrl) throw new Error('任务成功但未返回预览地址')
      return previewUrl
    }
    onStatus?.(status)
  }
  throw new Error('轮询超时（5 分钟），请稍后重试')
}

/**
 * preview_url（/preview/{id}?expires=&sign=）→ PDF 流式地址
 * （/api/doc/files/{id}?expires=&sign=）：两个接口用同一签名串，替换路径即可。
 */
export function previewUrlToStreamUrl(previewUrl: string): string {
  const u = new URL(previewUrl, window.location.origin)
  return u.pathname.replace(/\/preview\//, '/api/doc/files/') + '?' + u.searchParams.toString()
}
