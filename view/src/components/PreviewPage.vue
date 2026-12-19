<script setup lang="ts">
// 预览页：pdf.js 官方 viewer 渲染 PDF 产物（viewer 本地打包于 public/viewer/，内网可用）；
// HTML 产物（xls/et 及 off 模式回退转码的 xlsx）走 iframe 直嵌流式地址（gateway 按 text/html 下发）；
// OFD 产物走 iframe 直嵌本地打包的 cnofd 阅读器（public/ofd/，kkFileView 同款，
// 阅读器自己按 ?file= 拉流解析渲染，自带缩放/翻页/打印工具栏）；
// 直通 xlsx 原文件走 iframe 直嵌本地打包的 Luckysheet 阅读器（public/xlsx/，vendor 自
// kkFileView，?file= 拉流解析渲染，只读；多 sheet 页签/行列标头内置）
// 三种打开方式见 preview.ts：
// - ?url=<文件地址>：一站式 —— 页面自建任务并轮询（AJAX），拿到流式地址后原地内嵌
//   渲染，地址栏全程不变（业务系统嵌入 / 首页演示都走这条）
// - ?task_id=&expires=&sign= 或生产 /preview/{task_id}：签名模式，直接流式加载
// - ?stream=<流式地址>：手动调试兜底（可配 &ext=html 指定产物类型）
// 加载编排：loading 覆盖层贯穿全程（建任务/轮询 → viewer 资源 → PDF 下载渲染），
// PDF 监听 viewer eventBus 的 documentloaded（数据下载完 + 首页渲染完）才淡出亮出内容，
// HTML/OFD 产物 iframe load 即就绪（渲染进度由阅读器自身的 loading 展示）；
// iframe 在覆盖层底下提前挂载加载，避免切出来还是白屏
import { onMounted, ref } from 'vue'
import { resolvePreviewContext } from '../preview'
import { createTask, extFromPreviewUrl, pollTask, previewUrlToStreamUrl } from '../utils/preview-api'

// viewer 页地址：dev 下 vite 直接服务 public/viewer/；生产下产物由 gateway /static 托管
// （iframe 与页面同源，viewer 内部再以 ?file= 加载流式地址）
const VIEWER_BASE = import.meta.env.DEV ? '/viewer/web/viewer.html' : '/static/viewer/web/viewer.html'
// OFD 阅读器页地址（cnofd，vendor 自 kkFileView，自带 ?file= 拉流渲染）
const OFD_VIEWER_BASE = import.meta.env.DEV ? '/ofd/index.html' : '/static/ofd/index.html'
// xlsx 阅读器页地址（Luckysheet + LuckyExcel，vendor 自 kkFileView，?file= 拉流解析渲染）
const XLSX_VIEWER_BASE = import.meta.env.DEV ? '/xlsx/index.html' : '/static/xlsx/index.html'
// loading 动图（public/images/ 本地资源，dev 由 vite 服务；生产由 gateway /static 托管）
const LOADING_GIF = import.meta.env.DEV ? '/images/loading.gif' : '/static/images/loading.gif'

// 就绪兜底：viewer 内部报错（流地址 4xx/5xx、事件名随版本漂移等）时不会触发
// documentloaded，超时撤掉覆盖层，让 viewer 自己的错误页露出来
const READY_FALLBACK_MS = 15000

const errorMsg = ref('')
const loading = ref(true)
/** 就绪后指向的 iframe 地址：HTML 产物为流式地址直嵌，其余为 viewer 页（带 file 参数） */
const frameSrc = ref('')
/** HTML/OFD 产物分支：true 时 iframe load 即就绪，不走 pdf.js 事件 */
const isHtml = ref(false)
/** iframe 引用：load 后经 contentWindow 挂接 viewer 就绪事件（仅 pdf 分支） */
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

// iframe load 分支：HTML 产物（含内联 base64 图）随文档加载完成即就绪；
// PDF 产物仍走 pdf.js viewer 的 documentloaded 事件
function onFrameLoad() {
  if (isHtml.value) {
    reveal()
    return
  }
  hookViewerReady()
}

onMounted(async () => {
  const ctx = resolvePreviewContext()
  let streamUrl = ctx.streamUrl
  let ext = ctx.fileExt

  if (ctx.mode === 'onestop') {
    // 标签页标题带文件名（预览服务-文件名），多文档预览时一眼可辨；
    // 签名/调试模式拿不到文件信息，保持页面默认标题
    const rawName = ctx.fileUrl.split('/').pop()?.split('?')[0] || ''
    if (rawName) {
      try {
        const name = decodeURIComponent(rawName)
        if (name) document.title = `预览服务-${name}`
      } catch {
        // 文件名 URL 编码异常时不动标题
      }
    }
    // 一站式：AJAX 建任务 → 轮询 → 拿流式地址，全程不碰地址栏；
    // 在途状态不展示文案（排队中/转码中），只给 loading 图标
    try {
      const created = await createTask(ctx.fileUrl)
      // 命中已完成的转码结果时 createTask 直接带回预览地址，免去轮询等待
      const previewUrl = created.previewUrl ?? (await pollTask(created.taskId))
      ext = extFromPreviewUrl(previewUrl)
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
  // HTML 产物（xls/et 及 off 回退转码的 xlsx）：iframe 直接加载流式地址（gateway 按 text/html 下发）；
  // OFD 产物：iframe 加载本地 cnofd 阅读器，由它按 file 参数自行拉流渲染；
  // 直通 xlsx：iframe 加载本地 Luckysheet 阅读器，由它按 file 参数自行拉流解析渲染原文件；
  // 官方 viewer 要求 file 参数：相对路径按 viewer 页自身位置解析，这里统一给绝对地址
  const abs = new URL(streamUrl, window.location.origin).toString()
  isHtml.value = ext === 'html' || ext === 'ofd' || ext === 'xlsx'
  if (ext === 'ofd') {
    frameSrc.value = `${OFD_VIEWER_BASE}?file=${encodeURIComponent(abs)}`
  } else if (ext === 'xlsx') {
    frameSrc.value = `${XLSX_VIEWER_BASE}?file=${encodeURIComponent(abs)}`
  } else {
    frameSrc.value = isHtml.value ? abs : `${VIEWER_BASE}?file=${encodeURIComponent(abs)}`
  }
})
</script>

<template>
  <iframe
    v-if="frameSrc"
    ref="frameEl"
    :src="frameSrc"
    class="viewer-frame"
    title="文档预览"
    @load="onFrameLoad"
  />
  <transition name="mdv-fade">
    <div v-if="loading" class="loading">
      <div class="loading-inner">
        <img class="spinner" :src="LOADING_GIF" alt="" />
        <p class="loading-text">文件解析中，请稍候…</p>
      </div>
    </div>
  </transition>
  <div v-if="errorMsg" class="error">预览失败：{{ errorMsg }}</div>
</template>

<style>
body { margin: 0; background: #fff; font-family: system-ui, sans-serif; }
.error { color: #d93026; padding: 24px; text-align: center; white-space: pre-wrap; }

/* viewer 全屏铺满 */
.viewer-frame {
  position: fixed; inset: 0;
  width: 100%; height: 100%;
  border: none;
}

/* 全屏 loading：不透明底盖住底下正在加载的内容，就绪后淡出亮出内容 */
.loading {
  position: fixed; inset: 0; z-index: 5;
  display: flex; align-items: center; justify-content: center;
  background: #fff;
}
.loading-inner { text-align: center; }
.spinner {
  display: block;
  width: 64px; height: 64px;
  margin: 0 auto;
}
.loading-text {
  margin: 12px 0 0;
  font-size: 14px;
  color: #909399;
}

/* loading 淡出 */
.mdv-fade-leave-active { transition: opacity .35s ease; }
.mdv-fade-leave-to { opacity: 0; }
</style>
