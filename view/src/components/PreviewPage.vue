<script setup lang="ts">
// 预览页：pdf.js 渲染转码产物 PDF（pdf.js 本地打包，内网可用）
// 三种打开方式见 preview.ts：
// - ?url=<文件地址>：一站式 —— 页面自建任务并轮询（AJAX），loading 转圈后原地渲染，
//   地址栏全程不变（业务系统嵌入 / 首页演示都走这条）
// - ?task_id=&expires=&sign= 或生产 /preview/{task_id}：签名模式，直接流式加载
// - ?stream=<流式地址>：手动调试兜底
import * as pdfjsLib from 'pdfjs-dist'
import workerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url'
import { onMounted, ref } from 'vue'
import { resolvePreviewContext } from '../preview'
import { createTask, pollTask, previewUrlToStreamUrl } from '../utils/preview-api'

pdfjsLib.GlobalWorkerOptions.workerSrc = workerUrl

const pageInfo = ref('')
const errorMsg = ref('')
const loading = ref(false)
const pagesEl = ref<HTMLElement | null>(null)

onMounted(async () => {
  const ctx = resolvePreviewContext()
  if (ctx.mode === 'onestop') {
    // 一站式：AJAX 建任务 → 轮询 → 原地渲染，全程不碰地址栏；
    // 在途状态不展示文案（排队中/转码中），只给 loading 图标
    loading.value = true
    try {
      const created = await createTask(ctx.fileUrl)
      // 命中已完成的转码结果时 createTask 直接带回预览地址，免去轮询等待
      const previewUrl = created.previewUrl ?? (await pollTask(created.taskId))
      await renderDocument(previewUrlToStreamUrl(previewUrl))
    } catch (e) {
      errorMsg.value = e instanceof Error && e.message ? e.message : String(e)
    } finally {
      loading.value = false
    }
    return
  }

  if (!ctx.streamUrl) {
    errorMsg.value = '缺少预览参数（url / task_id / expires / sign）。'
    return
  }
  try {
    await renderDocument(ctx.streamUrl)
  } catch (e) {
    errorMsg.value = e instanceof Error && e.message ? e.message : String(e)
  }
})

// 拉取并逐页渲染 PDF（按容器宽度缩放）
async function renderDocument(streamUrl: string) {
  const container = pagesEl.value
  if (!container) return
  const doc = await pdfjsLib.getDocument(streamUrl).promise
  pageInfo.value = `（共 ${doc.numPages} 页）`
  for (let i = 1; i <= doc.numPages; i++) {
    const page = await doc.getPage(i)
    const scale = Math.min(1.5, (container.clientWidth - 32) / page.getViewport({ scale: 1 }).width)
    const viewport = page.getViewport({ scale })
    const canvas = document.createElement('canvas')
    canvas.width = viewport.width
    canvas.height = viewport.height
    container.appendChild(canvas)
    await page.render({ canvasContext: canvas.getContext('2d')!, viewport }).promise
  }
}
</script>

<template>
  <div class="toolbar">文档预览 <span>{{ pageInfo }}</span></div>
  <div ref="pagesEl" class="pages"></div>
  <div v-if="loading" class="loading"><span class="spinner"></span></div>
  <div v-if="errorMsg" class="error">预览失败：{{ errorMsg }}</div>
</template>

<style>
body { margin: 0; background: #525659; font-family: system-ui, sans-serif; }
.toolbar {
  position: sticky; top: 0; z-index: 10; padding: 8px 16px;
  background: #323639; color: #f1f1f1; font-size: 14px;
}
.pages { display: flex; flex-direction: column; align-items: center; gap: 8px; padding: 16px; min-height: 40vh; }
.pages canvas { background: #fff; box-shadow: 0 2px 8px rgba(0,0,0,.4); max-width: 100%; }
.error { color: #ff9a9a; padding: 24px; text-align: center; white-space: pre-wrap; }

/* 一站式模式的全屏 loading：仅转圈图标，不展示过程文案 */
.loading {
  position: fixed; inset: 0; z-index: 5;
  display: flex; align-items: center; justify-content: center;
}
.spinner {
  width: 44px; height: 44px;
  border: 4px solid rgba(255, 255, 255, .25);
  border-top-color: #5b9dff;
  border-radius: 50%;
  animation: mdv-spin 1s linear infinite;
}
@keyframes mdv-spin { to { transform: rotate(360deg); } }
</style>
