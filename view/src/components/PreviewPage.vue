<script setup lang="ts">
// 预览页：pdf.js 官方 viewer 渲染转码产物（viewer 本地打包于 public/viewer/，内网可用）
// 三种打开方式见 preview.ts：
// - ?url=<文件地址>：一站式 —— 页面自建任务并轮询（AJAX），拿到流式地址后原地内嵌
//   viewer 渲染，地址栏全程不变（业务系统嵌入 / 首页演示都走这条）
// - ?task_id=&expires=&sign= 或生产 /preview/{task_id}：签名模式，直接流式加载
// - ?stream=<流式地址>：手动调试兜底
// 加载编排：loading 覆盖层贯穿全程（建任务/轮询 → viewer 资源 → PDF 下载渲染），
// 监听 viewer eventBus 的 documentloaded（数据下载完 + 首页渲染完）才淡出亮出内容；
// iframe 在覆盖层底下提前挂载加载，避免切出来还是白屏
import { onMounted, ref } from 'vue'
import { resolvePreviewContext } from '../preview'
import { createTask, pollTask, previewUrlToStreamUrl } from '../utils/preview-api'

// viewer 页地址：dev 下 vite 直接服务 public/viewer/；生产下产物由 gateway /static 托管
// （iframe 与页面同源，viewer 内部再以 ?file= 加载流式地址）
const VIEWER_BASE = import.meta.env.DEV ? '/viewer/web/viewer.html' : '/static/viewer/web/viewer.html'
// loading 动图（public/images/ 本地资源，dev 由 vite 服务；生产由 gateway /static 托管）
const LOADING_GIF = import.meta.env.DEV ? '/images/loading.gif' : '/static/images/loading.gif'

// 就绪兜底：viewer 内部报错（流地址 4xx/5xx、事件名随版本漂移等）时不会触发
// documentloaded，超时撤掉覆盖层，让 viewer 自己的错误页露出来
const READY_FALLBACK_MS = 15000

const errorMsg = ref('')
const loading = ref(true)
/** 就绪后指向 viewer 页（带 file 参数），模板挂载 iframe 开始加载 */
const viewerSrc = ref('')
/** iframe 引用：load 后经 contentWindow 挂接 viewer 就绪事件 */
const frameEl = ref<HTMLIFrameElement>()

function reveal() {
  loading.value = false
}

// iframe load 后挂接 viewer 内部就绪事件（window.PDFViewerApplication 由官方 viewer 暴露）
function hookViewerReady() {
  const app = (frameEl.value?.contentWindow as unknown as {
    PDFViewerApplication?: {
      eventBus: { on: (name: string, cb: () => void) => void }
      pdfViewer?: { pdfDocument?: unknown }
    }
  })?.PDFViewerApplication
  // 拿不到内部 API（异常场景）直接放行，交还给 viewer 自身 UI
  if (!app?.eventBus) {
    reveal()
    return
  }
  const timer = window.setTimeout(reveal, READY_FALLBACK_MS)
  const done = () => {
    window.clearTimeout(timer)
    reveal()
  }
  // 本地缓存等场景加载极快时事件可能已错过，按现状判断
  if (app.pdfViewer?.pdfDocument) {
    done()
    return
  }
  app.eventBus.on('documentloaded', done)
}

onMounted(async () => {
  const ctx = resolvePreviewContext()
  let streamUrl = ctx.streamUrl

  if (ctx.mode === 'onestop') {
    // 一站式：AJAX 建任务 → 轮询 → 拿流式地址，全程不碰地址栏；
    // 在途状态不展示文案（排队中/转码中），只给 loading 图标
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
  }

  if (!streamUrl) {
    errorMsg.value = '缺少预览参数（url / task_id / expires / sign）。'
    loading.value = false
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
    ref="frameEl"
    :src="viewerSrc"
    class="viewer-frame"
    title="文档预览"
    @load="hookViewerReady"
  />
  <transition name="mdv-fade">
    <div v-if="loading" class="loading"><img class="spinner" :src="LOADING_GIF" alt="" /></div>
  </transition>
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

/* 全屏 loading：不透明底盖住底下正在加载的 viewer，就绪后淡出亮出内容；
   仅转圈图标，不展示过程文案 */
.loading {
  position: fixed; inset: 0; z-index: 5;
  display: flex; align-items: center; justify-content: center;
  background: #525659;
}
.spinner {
  display: block;
  width: 64px; height: 64px;
}

/* loading 淡出 */
.mdv-fade-leave-active { transition: opacity .35s ease; }
.mdv-fade-leave-to { opacity: 0; }
</style>
