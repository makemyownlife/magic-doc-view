<script setup lang="ts">
// 首页：产品门面 + Demo 入口（多屏营销页）。
// 一站式预览入口是预览页的 ?url= 模式（preview.html?url=…）：页面内 AJAX 建任务/轮询，
// loading 转圈后原地渲染 PDF，地址栏全程不变 —— 见 PreviewPage.vue 与 utils/preview-api.ts。
// 本页 ?url= 仅做收敛跳转：重定向到预览页的同参数地址，不再自建任务。
import { onMounted, ref } from 'vue'
import { API_BASE } from '../utils/preview-api'

// 项目仓库（导航与页脚的"接入说明"外链）
const REPO_URL = 'https://github.com/makemyownlife/magic-doc-view'

// 演示区默认预填的示例文件（可直接提交）
const inputUrl = ref('https://javayong.cn/pics/1.pptx')

onMounted(() => {
  // ?url= 收敛到预览页一站式模式（preview.html?url=…），本页只做跳转
  const url = new URLSearchParams(window.location.search).get('url')
  if (url) location.replace(onestopPreviewHref(url))
})

// 一站式预览页地址：dev 下 vite 直接服务 /preview.html；生产下前端产物由 gateway /static 托管
function onestopPreviewHref(fileUrl: string): string {
  const base = import.meta.env.DEV && !API_BASE ? '/preview.html' : '/static/preview.html'
  return `${base}?url=${encodeURIComponent(fileUrl)}`
}

// Demo 区入口：新窗口打开预览页一站式流程（本页停在原地，可继续换地址试跑）。
// 用户手势触发 window.open，不受浏览器弹窗拦截影响
function openPreviewDemo() {
  const fileUrl = inputUrl.value.trim()
  if (!fileUrl) return
  window.open(onestopPreviewHref(fileUrl), '_blank')
}
</script>

<template>
  <div class="mdv-home">
    <!-- ========== 顶部导航 ========== -->
    <nav class="nav">
      <a class="brand" href="#hero">magic-<span>doc-view</span></a>
      <div class="nav-links">
        <a :href="REPO_URL" target="_blank" rel="noopener">GitHub</a>
      </div>
    </nav>

    <!-- ========== Hero ========== -->
    <header id="hero" class="hero">
      <h1>开箱即用的文档在线预览</h1>
      <p class="hero-sub">
        统一的文件预览入口：提交文件链接，服务端转码为 PDF 并签发带签名的预览地址，
        前端用 pdf.js 流式渲染。一个容器完成网关与转码，接入只需一个 URL。
      </p>
      <div class="hero-actions">
        <a class="btn btn-primary" href="#demo">开始体验</a>
        <a class="btn btn-ghost" :href="REPO_URL" target="_blank" rel="noopener">查看接入说明</a>
      </div>
      <div class="hero-formats">
        <span v-for="f in ['doc', 'docx', 'xls', 'xlsx', 'ppt', 'pptx', 'pdf']" :key="f" class="chip">{{ f }}</span>
      </div>
    </header>

    <!-- ========== Demo Lab ========== -->
    <section id="demo" class="section section-alt demo-section">
      <div class="demo-card">
        <h2 class="demo-title">在线演示</h2>

        <form class="input-row" @submit.prevent="openPreviewDemo">
          <input
            v-model="inputUrl"
            type="text"
            placeholder="https://javayong.cn/pics/1.pptx"
          />
          <button type="submit" :disabled="!inputUrl.trim()">预览</button>
        </form>
        <ul class="demo-notes">
          <li>点击「预览」在新窗口打开 <code>preview.html?url=&lt;<span class="nb">文件地址</span>&gt;</code>，自动建任务并轮询（loading 图标）。</li>
          <li>转码完成后原地渲染 PDF，<strong>地址栏全程不变</strong>。</li>
          <li>业务系统嵌入同款 URL 即可获得一致的预览体验。</li>
          <li>文件地址需能被部署服务器访问（公网可达）。</li>
        </ul>
      </div>
    </section>

    <!-- ========== 页脚 ========== -->
    <footer class="footer">
      <a :href="REPO_URL" target="_blank" rel="noopener">magic-doc-view</a>
      <span>· 开箱即用的文档在线预览服务</span>
    </footer>
  </div>
</template>

<style>
/* 全局基线（本组件只在 index 入口加载，不影响 preview 页） */
html { scroll-behavior: smooth; }
body { margin: 0; background: #f5f6f8; font-family: system-ui, -apple-system, sans-serif; }
</style>

<style scoped>
.mdv-home { color: #1f2329; }

/* ===== 导航 ===== */
.nav {
  position: sticky; top: 0; z-index: 20;
  display: flex; align-items: center; justify-content: space-between;
  padding: 12px 5vw;
  background: rgba(15, 23, 42, .92); backdrop-filter: blur(6px);
}
.brand { font-weight: 700; font-size: 16px; color: #fff; text-decoration: none; letter-spacing: .5px; }
.brand span { color: #5b9dff; }
.nav-links { display: flex; gap: 22px; }
.nav-links a { color: #cbd5e1; font-size: 14px; text-decoration: none; }
.nav-links a:hover { color: #fff; }

/* ===== Hero ===== */
.hero {
  padding: 96px 5vw 88px;
  background: linear-gradient(160deg, #0f172a 0%, #16233f 55%, #1d2f56 100%);
  color: #fff; text-align: center;
}
.hero-kicker { margin: 0 0 14px; font-size: 12px; letter-spacing: 3px; color: #5b9dff; }
.hero h1 { margin: 0 0 18px; font-size: 40px; letter-spacing: 1px; }
.hero-sub { max-width: 640px; margin: 0 auto 30px; font-size: 15px; line-height: 1.8; color: #cbd5e1; }
.hero-actions { display: flex; gap: 14px; justify-content: center; margin-bottom: 36px; }
.btn { padding: 11px 26px; font-size: 14px; border-radius: 8px; text-decoration: none; transition: opacity .15s; }
.btn:hover { opacity: .88; }
.btn-primary { color: #fff; background: #3370ff; font-weight: 600; }
.btn-ghost { color: #e2e8f0; border: 1px solid #475569; }
.hero-formats { display: flex; gap: 8px; justify-content: center; flex-wrap: wrap; max-width: 100%; }

/* ===== 格式标签 ===== */
.chip {
  display: inline-block; padding: 4px 12px; font-size: 12px;
  color: #93c5fd; background: rgba(91, 157, 255, .12); border: 1px solid rgba(91, 157, 255, .35);
  border-radius: 999px; font-family: ui-monospace, monospace;
}

/* ===== 通用分节 ===== */
.section { padding: 72px 5vw; max-width: 1000px; margin: 0 auto; }
.section-alt { background: #fff; max-width: none; }
.section-alt > * { max-width: 1000px; margin-left: auto; margin-right: auto; }

/* ===== Demo 卡片：表单 + 说明收进一块，视觉上成组 ===== */
.demo-section { background: #f4f7fb; }
.demo-card {
  max-width: 680px; margin: 0 auto; padding: 26px 28px;
  /* 内部用柔和的浅蓝渐变，不用纯白，避免与页面背景对比过硬 */
  background: linear-gradient(180deg, #fbfdff 0%, #f1f6ff 100%);
  border: 1px solid #c9d9f2; border-radius: 14px;
  box-shadow: 0 6px 22px rgba(51, 112, 255, .09);
}
/* 标题收进卡片当头部：左侧蓝色竖条 + 标题，与下面内容同属一块 */
.demo-title {
  display: flex; align-items: center; gap: 10px;
  margin: 0 0 18px; font-size: 19px; text-align: left; color: #1f2329;
}
.demo-title::before {
  content: ""; width: 4px; height: 18px; border-radius: 2px; background: #3370ff;
}

/* ===== Demo 表单 ===== */
.input-row { display: flex; gap: 10px; }
.input-row input {
  flex: 1; padding: 12px 14px; font-size: 14px;
  background: #fff; border: 1px solid #d3deef; border-radius: 8px; outline: none;
}
.input-row input:focus { border-color: #3370ff; box-shadow: 0 0 0 3px rgba(51, 112, 255, .12); }
.input-row button {
  padding: 12px 28px; font-size: 14px; font-weight: 600; color: #fff; background: #3370ff;
  border: none; border-radius: 8px; cursor: pointer;
}
.input-row button:disabled { background: #a9c6ff; cursor: not-allowed; }
/* 说明条目：逐条列出，避免长段落居中排版把词拆行 */
.demo-notes {
  margin: 20px 0 0; padding: 16px 0 0; list-style: none;
  border-top: 1px solid #dfe8f6;
  color: #6b7c93; font-size: 13px; line-height: 1.8; text-align: left;
}
.demo-notes li { position: relative; padding-left: 16px; margin-bottom: 4px; }
.demo-notes li::before {
  content: ""; position: absolute; left: 2px; top: 9px;
  width: 5px; height: 5px; border-radius: 50%; background: #a9c6ff;
}
.demo-notes strong { color: #3b4a61; font-weight: 600; }
.demo-notes code {
  padding: 1px 6px; background: #e6eefb; color: #4b5d78; border-radius: 4px; font-size: 12px;
  /* 长 URL 串允许断行，避免窄屏把页面撑出横向滚动条 */
  overflow-wrap: anywhere;
}
.demo-notes .nb { white-space: nowrap; }

/* ===== 页脚 ===== */
.footer {
  padding: 28px 5vw; text-align: center; font-size: 13px; color: #94a3b8;
  border-top: 1px solid #e2e8f0; background: #fff;
}
.footer a { color: #3370ff; text-decoration: none; }

/* ===== 窄屏适配 ===== */
@media (max-width: 720px) {
  .hero h1 { font-size: 28px; }
  .nav-links { gap: 14px; }
}
</style>
