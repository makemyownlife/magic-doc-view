<script setup lang="ts">
// 预览页：pdf.js 渲染转码产物 PDF（逻辑迁移自原 gateway/static/preview.html）
// pdf.js 本地打包（内网可用，不再依赖 CDN）
import * as pdfjsLib from 'pdfjs-dist'
import workerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url'
import { onMounted, ref } from 'vue'
import { resolvePreviewContext } from '../preview'

pdfjsLib.GlobalWorkerOptions.workerSrc = workerUrl

const pageInfo = ref('')
const errorMsg = ref('')
const pagesEl = ref<HTMLElement | null>(null)

onMounted(async () => {
  const { streamUrl } = resolvePreviewContext()
  const container = pagesEl.value
  if (!streamUrl) {
    errorMsg.value = '缺少预览参数（task_id / expires / sign）。本地调试可在地址后追加 ?stream=/api/doc/files/<task_id>?expires=..&sign=..'
    return
  }
  if (!container) {
    return
  }

  try {
    const doc = await pdfjsLib.getDocument(streamUrl).promise
    pageInfo.value = `（共 ${doc.numPages} 页）`
    for (let i = 1; i <= doc.numPages; i++) {
      const page = await doc.getPage(i)
      // 按容器宽度缩放，逐页渲染
      const scale = Math.min(1.5, (container.clientWidth - 32) / page.getViewport({ scale: 1 }).width)
      const viewport = page.getViewport({ scale })
      const canvas = document.createElement('canvas')
      canvas.width = viewport.width
      canvas.height = viewport.height
      container.appendChild(canvas)
      await page.render({ canvasContext: canvas.getContext('2d')!, viewport }).promise
    }
  } catch (e) {
    errorMsg.value = e instanceof Error && e.message ? e.message : String(e)
  }
})
</script>

<template>
  <div class="toolbar">文档预览 <span>{{ pageInfo }}</span></div>
  <div ref="pagesEl" class="pages"></div>
  <div v-if="errorMsg" class="error">预览失败：{{ errorMsg }}</div>
</template>

<style>
body { margin: 0; background: #525659; font-family: system-ui, sans-serif; }
.toolbar {
  position: sticky; top: 0; z-index: 10; padding: 8px 16px;
  background: #323639; color: #f1f1f1; font-size: 14px;
}
.pages { display: flex; flex-direction: column; align-items: center; gap: 8px; padding: 16px; }
.pages canvas { background: #fff; box-shadow: 0 2px 8px rgba(0,0,0,.4); max-width: 100%; }
.error { color: #ff9a9a; padding: 24px; text-align: center; white-space: pre-wrap; }
</style>
