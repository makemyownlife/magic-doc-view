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
        <a href="#capability">能力</a>
        <a href="#demo">在线演示</a>
        <a href="#api">接入</a>
        <a :href="REPO_URL" target="_blank" rel="noopener">GitHub</a>
      </div>
    </nav>

    <!-- ========== Hero ========== -->
    <header id="hero" class="hero">
      <p class="hero-kicker">PREVIEW ENGINE · DEMO PORTAL</p>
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

    <!-- ========== Capability Map ========== -->
    <section id="capability" class="section">
      <h2>能力地图</h2>
      <p class="section-sub">先快速扫一遍支持范围，再判断是否适合接入你的业务系统。</p>

      <div class="cards">
        <article class="card">
          <h3>Office 办公文档</h3>
          <p class="card-desc">面向日常业务流里最常见的 Word / Excel / PowerPoint 文档，服务端 LibreOffice 统一转码。</p>
          <div class="card-chips">
            <span v-for="f in ['doc', 'docx', 'xls', 'xlsx', 'ppt', 'pptx']" :key="f" class="chip">{{ f }}</span>
          </div>
        </article>
        <article class="card">
          <h3>PDF 文档</h3>
          <p class="card-desc">PDF 无需转码直通下发，流式 + Range 分块加载，大文件首屏也快。</p>
          <div class="card-chips">
            <span class="chip">pdf</span>
          </div>
        </article>
      </div>

      <div class="flow">
        <div class="flow-step"><i>1</i>提交文件 URL</div>
        <div class="flow-arrow">→</div>
        <div class="flow-step"><i>2</i>校验 · 签名 · 入队</div>
        <div class="flow-arrow">→</div>
        <div class="flow-step"><i>3</i>LibreOffice 转 PDF</div>
        <div class="flow-arrow">→</div>
        <div class="flow-step"><i>4</i>签发预览地址</div>
        <div class="flow-arrow">→</div>
        <div class="flow-step"><i>5</i>pdf.js 流式渲染</div>
      </div>

      <p class="section-note">
        暂不支持 CAD / 3D 模型、图片族、压缩包、音视频等格式；
        交互能力包括签名访问控制、SSRF 防护、PDF 流式 Range 加载与预览地址时效控制。
      </p>
    </section>

    <!-- ========== Demo Lab ========== -->
    <section id="demo" class="section section-alt">
      <h2>在线演示</h2>
      <p class="section-sub">贴入文件地址直接试跑完整链路：转码全程在新窗口完成，loading 后原地显示预览。</p>

      <form class="input-row" @submit.prevent="openPreviewDemo">
        <input
          v-model="inputUrl"
          type="text"
          placeholder="https://javayong.cn/pics/1.pptx"
        />
        <button type="submit" :disabled="!inputUrl.trim()">预览</button>
      </form>
      <p class="demo-hint">
        点击"预览"会打开 <code>preview.html?url=&lt;文件地址&gt;</code>（新窗口）：
        自动建任务并轮询（loading 图标），完成后原地渲染 PDF，地址栏全程不变。
        业务系统嵌入同款 URL 即可获得一致的预览体验；文件地址需能被部署服务器访问。
      </p>
    </section>

    <!-- ========== 接入 ========== -->
    <section id="api" class="section">
      <h2>接入方式</h2>
      <p class="section-sub">
        最简接入：直接嵌入一站式预览页 <code>preview.html?url=&lt;文件地址&gt;</code>；
        或按下方 API 分步接入（建任务拿 task_id，轮询到 success 后打开签发的预览地址）。
        建任务 / 查任务需携带调用方签名头（clientId + timestamp + signature）。
      </p>
      <table class="api-table">
        <thead>
          <tr><th>方法</th><th>路径</th><th>说明</th></tr>
        </thead>
        <tbody>
          <tr><td>POST</td><td><code>/api/doc/tasks</code></td><td>创建转码任务（SSRF 校验 + 扩展名白名单）</td></tr>
          <tr><td>GET</td><td><code>/api/doc/tasks/{id}</code></td><td>查询任务状态，success 时返回签发的预览地址</td></tr>
          <tr><td>GET</td><td><code>/preview/{id}</code></td><td>预览页（资源级验签，pdf.js 渲染）</td></tr>
          <tr><td>GET</td><td><code>/api/doc/files/{id}</code></td><td>PDF 流式下发，支持 Range 分块（206）</td></tr>
        </tbody>
      </table>
      <p class="section-note">
        更多细节（签名算法、部署形态、配置项）见 GitHub 仓库 README。
      </p>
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
.hero-formats { display: flex; gap: 8px; justify-content: center; flex-wrap: wrap; }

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
.section h2 { margin: 0 0 10px; font-size: 26px; text-align: center; }
.section-sub { margin: 0 auto 36px; max-width: 640px; text-align: center; color: #64748b; font-size: 14px; line-height: 1.7; }
.section-note { margin: 26px auto 0; max-width: 720px; text-align: center; color: #94a3b8; font-size: 13px; line-height: 1.7; }

/* ===== 能力卡片 ===== */
.cards { display: grid; grid-template-columns: 1fr 1fr; gap: 20px; }
.card {
  padding: 26px 28px; background: #fff; border: 1px solid #e2e8f0; border-radius: 12px;
  box-shadow: 0 1px 3px rgba(15, 23, 42, .04);
}
.card h3 { margin: 0 0 10px; font-size: 17px; }
.card-desc { margin: 0 0 16px; font-size: 13.5px; line-height: 1.7; color: #64748b; }
.card-chips { display: flex; gap: 8px; flex-wrap: wrap; }
.card-chips .chip { color: #3370ff; background: #eff4ff; border-color: #c3d7fe; }

/* ===== 工作原理流程条 ===== */
.flow {
  display: flex; align-items: center; justify-content: center; gap: 10px; flex-wrap: wrap;
  margin-top: 28px;
}
.flow-step {
  display: flex; align-items: center; gap: 8px;
  padding: 10px 16px; font-size: 13.5px; color: #334155;
  background: #fff; border: 1px solid #e2e8f0; border-radius: 10px;
}
.flow-step i {
  font-style: normal; width: 20px; height: 20px; line-height: 20px; text-align: center;
  font-size: 12px; color: #fff; background: #3370ff; border-radius: 50%;
}
.flow-arrow { color: #cbd5e1; font-size: 15px; }

/* ===== Demo 表单 ===== */
.input-row { display: flex; gap: 10px; max-width: 680px; margin: 0 auto; }
.input-row input {
  flex: 1; padding: 12px 14px; font-size: 14px;
  border: 1px solid #d4d7de; border-radius: 8px; outline: none;
}
.input-row input:focus { border-color: #3370ff; box-shadow: 0 0 0 3px rgba(51, 112, 255, .12); }
.input-row button {
  padding: 12px 28px; font-size: 14px; font-weight: 600; color: #fff; background: #3370ff;
  border: none; border-radius: 8px; cursor: pointer;
}
.input-row button:disabled { background: #a9c6ff; cursor: not-allowed; }
.demo-hint { margin: 18px auto 0; max-width: 680px; text-align: center; color: #94a3b8; font-size: 13px; line-height: 1.7; }
.demo-hint code { padding: 1px 6px; background: #eef1f5; border-radius: 4px; font-size: 12px; }

/* ===== API 表 ===== */
.api-table { width: 100%; border-collapse: collapse; font-size: 13.5px; background: #fff; border-radius: 12px; overflow: hidden; box-shadow: 0 1px 3px rgba(15, 23, 42, .04); }
.api-table th, .api-table td { padding: 12px 16px; text-align: left; border-bottom: 1px solid #eef1f5; }
.api-table th { color: #64748b; font-weight: 600; font-size: 12.5px; background: #f8fafc; }
.api-table tr:last-child td { border-bottom: none; }
.api-table td:first-child { color: #3370ff; font-weight: 600; font-family: ui-monospace, monospace; font-size: 12.5px; }
.api-table code { padding: 1px 6px; background: #eef1f5; border-radius: 4px; font-size: 12.5px; }

/* ===== 页脚 ===== */
.footer {
  padding: 28px 5vw; text-align: center; font-size: 13px; color: #94a3b8;
  border-top: 1px solid #e2e8f0; background: #fff;
}
.footer a { color: #3370ff; text-decoration: none; }

/* ===== 窄屏适配 ===== */
@media (max-width: 720px) {
  .hero h1 { font-size: 28px; }
  .cards { grid-template-columns: 1fr; }
  .nav-links { gap: 14px; }
  .flow-arrow { display: none; }
}
</style>
