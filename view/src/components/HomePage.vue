<script setup lang="ts">
// 首页：?url= 驱动的一站式预览入口（类 kkFileView 的 onlinePreview 用法）
// ?url=<文件地址> → POST /api/doc/tasks 创建任务 → 轮询状态 → 跳转签发的 /preview 地址
// 无 ?url= 时展示输入框，便于手动调试
import { onMounted, ref } from 'vue'
import { buildSignatureHeaders } from '../utils/simple-sign'

interface CommonResult<T> { code: number; msg: string; data?: T }
interface TaskData {
  task_id: string
  status: string
  preview_url?: string
}

// gateway 地址前缀：默认留空（同源相对路径）——
// dev 下由 vite proxy 转发到 gateway，整条链路留在 5173；生产下本页由 gateway 托管天然同源。
// 仅当想让页面跨域直连 gateway 时才设置（.env.development 里 VITE_API_BASE=http://...:8094）
const API_BASE = import.meta.env.VITE_API_BASE || ''

// 调用方签名认证（与 gateway auth 配置对应；见 utils/simple-sign.ts）
const CLIENT_ID = import.meta.env.VITE_CLIENT_ID || ''
const CLIENT_SECRET = import.meta.env.VITE_CLIENT_SECRET || ''

const inputUrl = ref('https://javayong.cn/pics/1.pptx')
const statusText = ref('')
const errorMsg = ref('')
const busy = ref(false)

onMounted(() => {
  const url = new URLSearchParams(window.location.search).get('url')
  if (url) {
    startPreview(url, true)
  }
})

// 跳 gateway 的插画错误页（/static/error.html 从 ?code=&msg= 读文案）。
// dev 下 /static 由 vite 代理到 gateway，两套环境同样可用
function gotoErrorPage(code: number | string, msg: string) {
  location.replace(`/static/error.html?code=${code}&msg=${encodeURIComponent(msg)}`)
}

// auto=true：来自地址栏 ?url= 的一站式流程，失败跳错误页（外部嵌入场景无输入框可回）；
// auto=false：手动输入框模式，行内报错便于修改重试
async function startPreview(rawUrl: string, auto: boolean) {
  const fileUrl = rawUrl.trim()
  if (!fileUrl) {
    errorMsg.value = '请提供文件地址（地址栏 ?url= 或下方输入框）'
    return
  }
  busy.value = true
  errorMsg.value = ''
  try {
    statusText.value = '创建转码任务…'
    const fileName = fileUrl.split('/').pop()?.split('?')[0] || 'document'
    const res = await fetch(`${API_BASE}/api/doc/tasks`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        ...buildSignatureHeaders(CLIENT_ID, CLIENT_SECRET),
      },
      body: JSON.stringify({ file_url: fileUrl, file_name: fileName }),
    }).then(r => r.json() as Promise<CommonResult<{ task_id: string; status: string }>>)
    if (res.code !== 0 || !res.data) {
      throw new Error(res.msg || `创建任务失败（code=${res.code}）`)
    }

    const previewUrl = await pollTask(res.data.task_id)
    statusText.value = '转码完成，跳转预览页…'
    location.replace(previewTarget(previewUrl))
  } catch (e) {
    const msg = e instanceof Error && e.message ? e.message : String(e)
    if (auto) {
      gotoErrorPage(400, msg)
      return
    }
    errorMsg.value = msg
    statusText.value = ''
    busy.value = false
  }
}

// 预览页跳转目标：
// - dev（vite 同源代理）：落到 vite 服务的 /preview.html，task_id 与签名参数透传，页面可热更新调试
// - prod / 直连模式：用 gateway 签发的 /preview/{task_id}?expires=&sign= 原地址
//   （gateway 验签后原样返回同一 Vue 预览页，页面从路径解析 task_id）
function previewTarget(previewUrl: string): string {
  if (import.meta.env.DEV && !API_BASE) {
    const u = new URL(previewUrl, window.location.origin)
    const taskId = u.pathname.match(/\/preview\/([^/]+)/)?.[1] ?? ''
    const p = u.searchParams
    return `/preview.html?task_id=${encodeURIComponent(taskId)}` +
      `&expires=${encodeURIComponent(p.get('expires') ?? '')}` +
      `&sign=${encodeURIComponent(p.get('sign') ?? '')}`
  }
  return API_BASE + previewUrl
}

async function pollTask(taskId: string): Promise<string> {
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
    // 任务失败由 code != 0 承载（gateway 对 failed 任务返回错误信封，msg=失败原因），
    // code=0 时只剩 pending / transcoding 两种在途状态
    statusText.value = status === 'pending' ? '排队中…' : '转码中…'
  }
  throw new Error('轮询超时（5 分钟），请稍后重试')
}
</script>

<template>
  <div class="home">
    <h1>文档预览服务</h1>
    <p class="hint">输入文件地址开始预览（也可通过地址栏 ?url= 直接传入）。文件地址需能被转码 worker 访问。</p>
    <form class="input-row" @submit.prevent="startPreview(inputUrl, false)">
      <input
        v-model="inputUrl"
        type="text"
        placeholder="https://javayong.cn/pics/1.pptx"
        :disabled="busy"
      />
      <button type="submit" :disabled="busy || !inputUrl.trim()">预览</button>
    </form>
    <p v-if="statusText" class="status">{{ statusText }}</p>
    <p v-if="errorMsg" class="error">{{ errorMsg }}</p>
  </div>
</template>

<style>
body { margin: 0; background: #f5f6f8; font-family: system-ui, sans-serif; }
.home { max-width: 640px; margin: 12vh auto 0; padding: 0 16px; }
.home h1 { font-size: 22px; color: #1f2329; }
.hint { color: #86909c; font-size: 13px; }
.input-row { display: flex; gap: 8px; margin-top: 16px; }
.input-row input {
  flex: 1; padding: 10px 12px; font-size: 14px;
  border: 1px solid #d4d7de; border-radius: 6px; outline: none;
}
.input-row input:focus { border-color: #3370ff; }
.input-row button {
  padding: 10px 20px; font-size: 14px; color: #fff; background: #3370ff;
  border: none; border-radius: 6px; cursor: pointer;
}
.input-row button:disabled { background: #a9c6ff; cursor: not-allowed; }
.status { margin-top: 16px; color: #3370ff; font-size: 14px; }
.error { margin-top: 16px; color: #f53f3f; font-size: 14px; white-space: pre-wrap; }
</style>
