<script setup lang="ts">
// 预览页：pdf.js 官方 viewer 渲染转码产物（viewer 本地打包于 public/viewer/，内网可用）
// 三种打开方式见 preview.ts：
// - ?url=<文件地址>：一站式 —— 页面自建任务并轮询（AJAX），拿到流式地址后原地内嵌
//   viewer 渲染，地址栏全程不变（业务系统嵌入 / 首页演示都走这条）
// - ?task_id=&expires=&sign= 或生产 /preview/{task_id}：签名模式，直接流式加载
// - ?stream=<流式地址>：手动调试兜底
import { onMounted, ref } from 'vue'
import { resolvePreviewContext } from '../preview'
import { createTask, pollTask, previewUrlToStreamUrl } from '../utils/preview-api'

// viewer 页地址：dev 下 vite 直接服务 public/viewer/；生产下产物由 gateway /static 托管
// （iframe 与页面同源，viewer 内部再以 ?file= 加载流式地址）
const VIEWER_BASE = import.meta.env.DEV ? '/viewer/web/viewer.html' : '/static/viewer/web/viewer.html'

const errorMsg = ref('')
const loading = ref(false)
/** 就绪后指向 viewer 页（带 file 参数），模板切换为全屏 iframe */
const viewerSrc = ref('')

onMounted(async () => {
  const ctx = resolvePreviewContext()
  let streamUrl = ctx.streamUrl

  if (ctx.mode === 'onestop') {
    // 一站式：AJAX 建任务 → 轮询 → 拿流式地址，全程不碰地址栏；
    // 在途状态不展示文案（排队中/转码中），只给 loading 图标
    loading.value = true
    try {
      const created = await createTask(ctx.fileUrl)
      // 命中已完成的转码结果时 createTask 直接带回预览地址，免去轮询等待
      const previewUrl = created.previewUrl ?? (await pollTask(created.taskId))
      streamUrl = previewUrlToStreamUrl(previewUrl)
    } catch (e) {
      errorMsg.value = e instanceof Error && e.message ? e.message : String(e)
      loading.value = false
      return
    }
    loading.value = false
  }

  if (!streamUrl) {
    errorMsg.value = '缺少预览参数（url / task_id / expires / sign）。'
    return
  }
  // 官方 viewer 要求 file 参数：相对路径按 viewer 页自身位置解析，这里统一给绝对地址
  const abs = new URL(streamUrl, window.location.origin).toString()
  viewerSrc.value = `${VIEWER_BASE}?file=${encodeURIComponent(abs)}`
})
</script>

<template>
  <iframe
    v-if="viewerSrc"
    :src="viewerSrc"
    class="viewer-frame"
    title="文档预览"
  />
  <div v-if="loading" class="loading"><span class="spinner"></span></div>
  <div v-if="errorMsg" class="error">预览失败：{{ errorMsg }}</div>
</template>

<style>
body { margin: 0; background: #525659; font-family: system-ui, sans-serif; }
.error { color: #ff9a9a; padding: 24px; text-align: center; white-space: pre-wrap; }

/* viewer 全屏铺满 */
.viewer-frame {
  position: fixed; inset: 0;
  width: 100%; height: 100%;
  border: none;
}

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
