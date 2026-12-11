<script setup lang="ts">
// 首页：产品门面 + Demo 入口（多屏营销页）。
// 一站式预览入口是预览页的 ?url= 模式（preview.html?url=…）：页面内 AJAX 建任务/轮询，
// loading 转圈后原地渲染 PDF，地址栏全程不变 —— 见 PreviewPage.vue 与 utils/preview-api.ts。
// 本页 ?url= 仅做收敛跳转：重定向到预览页的同参数地址，不再自建任务。
import { onMounted, ref } from 'vue'

// 项目仓库（导航与页脚的"接入说明"外链）
const REPO_URL = 'https://github.com/makemyownlife/magic-doc-view'

// 演示区默认预填的示例文件（可直接提交）
const inputUrl = ref('https://javayong.cn/pics/1.pptx')

// 快捷试跑的示例文件（点击即填入输入框）
const SAMPLE_FILES = [
  { label: 'PPT', url: 'https://javayong.cn/pics/1.pptx' },
  { label: 'PDF', url: 'https://javayong.cn/pics/demo.pdf' },
]

// 支持格式（按本项目实际能力归类，不列未实现的类型）
const FORMATS = [
  { title: '办公文档', types: 'Word / PPT / WPS / LibreOffice' },
  { title: '表格文档', types: 'Excel · 宽表不切分' },
  { title: 'PDF 文档', types: '原样直通 · 流式下发' },
  { title: '版式文档', types: 'OFD · 纯前端渲染' },
]

onMounted(() => {
  // ?url= 收敛到预览页一站式模式（preview.html?url=…），本页只做跳转
  const url = new URLSearchParams(window.location.search).get('url')
  if (url) location.replace(onestopPreviewHref(url))
})

// 一站式预览页地址：dev 下 vite 直接服务 /preview.html；
// 生产下 gateway 也暴露 /preview.html 路由（与 dev 路径一致，示例代码无需区分环境）
function onestopPreviewHref(fileUrl: string): string {
  return `/preview.html?url=${encodeURIComponent(fileUrl)}`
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
      <a class="brand" href="#hero">魔法<span>预览</span></a>
      <div class="nav-links">
        <a href="#how">接入</a>
        <a href="#demo">演示</a>
        <a class="nav-github" :href="REPO_URL" target="_blank" rel="noopener">GitHub</a>
      </div>
    </nav>

    <!-- ========== Hero ========== -->
    <header id="hero" class="hero">
      <!-- 装饰背景：网格 + 双色光晕 -->
      <div class="hero-bg" aria-hidden="true">
        <i class="glow glow-blue"></i>
        <i class="glow glow-cyan"></i>
        <i class="grid"></i>
      </div>

      <p class="hero-kicker">Self-hosted · 开箱即用</p>
      <h1>开箱即用的<em>文档在线预览</em></h1>
      <p class="hero-sub">
        统一的文件预览入口：提交文件链接，服务端转码为 PDF 并签发带签名的预览地址，
        前端用 pdf.js 流式渲染。一个容器完成网关与转码，接入只需一个 URL。
      </p>
      <div class="hero-actions">
        <a class="btn btn-primary" href="#demo">开始体验</a>
        <a class="btn btn-ghost" :href="REPO_URL" target="_blank" rel="noopener">查看接入说明</a>
      </div>
      <div class="hero-formats">
        <span v-for="f in ['doc', 'docx', 'xls', 'xlsx', 'ppt', 'pptx', 'wps', 'et', 'dps', 'pdf', 'ofd']" :key="f" class="chip">{{ f }}</span>
      </div>
    </header>

    <!-- ========== 接入代码 + 支持格式 ========== -->
    <section id="how" class="section how-section">
      <div class="how-grid">
        <!-- 左：接入代码 -->
        <div class="how-code">
          <div class="code-head">
            <span class="code-dot dot-r"></span>
            <span class="code-dot dot-y"></span>
            <span class="code-dot dot-g"></span>
            <span class="code-name">preview.js</span>
          </div>
          <pre class="code-body"><code><span class="c-key">const</span> fileUrl = <span class="c-str">'https://example.com/files/test.docx'</span>;
<span class="c-key">const</span> preview = <span class="c-str">'/preview.html?url='</span>
  + <span class="c-fn">encodeURIComponent</span>(fileUrl);
<span class="c-key">window</span>.<span class="c-fn">open</span>(preview);</code></pre>
          <p class="code-note">
            拼一个 URL 就完成接入：页面内自动建任务、轮询转码、原地渲染，
            <strong>地址栏全程不变</strong>；也可改用带签名的 <code>/preview/{task_id}</code> 由服务端签发。
          </p>
        </div>

        <!-- 右：支持格式 -->
        <div class="how-formats">
          <h3 class="fmt-title">支持格式</h3>
          <div class="fmt-grid">
            <div v-for="f in FORMATS" :key="f.title" class="fmt-card">
              <h4>{{ f.title }}</h4>
              <p>{{ f.types }}</p>
            </div>
          </div>
        </div>
      </div>
    </section>

    <!-- ========== Demo Lab ========== -->
    <section id="demo" class="section demo-section">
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
        <div class="sample-row">
          <span>快捷试一下：</span>
          <button
            v-for="s in SAMPLE_FILES" :key="s.label"
            type="button" class="sample-chip" @click="inputUrl = s.url"
          >{{ s.label }}</button>
        </div>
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
      <div class="footer-inner">
        <a class="footer-brand" :href="REPO_URL" target="_blank" rel="noopener">magic-<span>doc-view</span></a>
        <span class="footer-tag">开箱即用的文档在线预览服务</span>
      </div>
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
  background: rgba(15, 23, 42, .85); backdrop-filter: blur(8px);
  border-bottom: 1px solid rgba(148, 163, 184, .15);
}
.brand { font-weight: 700; font-size: 16px; color: #fff; text-decoration: none; letter-spacing: .5px; }
.brand span { color: #5b9dff; }
.nav-links { display: flex; align-items: center; gap: 22px; }
.nav-links a { color: #cbd5e1; font-size: 14px; text-decoration: none; transition: color .15s; }
.nav-links a:hover { color: #fff; }
.nav-github {
  padding: 5px 14px; border: 1px solid #475569; border-radius: 999px;
  transition: border-color .15s, color .15s;
}
.nav-github:hover { border-color: #93c5fd; color: #fff; }

/* ===== Hero ===== */
.hero {
  position: relative; overflow: hidden;
  padding: 104px 5vw 96px;
  background: linear-gradient(165deg, #0b1220 0%, #101c33 50%, #16294d 100%);
  color: #fff; text-align: center;
}
/* 装饰背景层：双色光晕 + 细网格，纯 CSS 不引资源 */
.hero-bg { position: absolute; inset: 0; pointer-events: none; }
.hero-bg .glow { position: absolute; border-radius: 50%; filter: blur(90px); opacity: .45; }
.glow-blue { width: 480px; height: 480px; left: -120px; top: -160px; background: #2563eb; }
.glow-cyan { width: 420px; height: 420px; right: -100px; bottom: -180px; background: #0891b2; opacity: .3; }
.hero-bg .grid {
  position: absolute; inset: 0;
  background-image:
    linear-gradient(rgba(148, 163, 184, .08) 1px, transparent 1px),
    linear-gradient(90deg, rgba(148, 163, 184, .08) 1px, transparent 1px);
  background-size: 44px 44px;
  /* 上下淡出，只在中部露出若隐若现的网格 */
  mask-image: radial-gradient(ellipse 75% 65% at 50% 40%, #000 30%, transparent 75%);
  -webkit-mask-image: radial-gradient(ellipse 75% 65% at 50% 40%, #000 30%, transparent 75%);
}
.hero > :not(.hero-bg) { position: relative; z-index: 1; }

.hero-kicker {
  display: inline-block; margin: 0 0 20px; padding: 6px 16px;
  font-size: 12px; letter-spacing: 2px; color: #93c5fd;
  background: rgba(91, 157, 255, .1); border: 1px solid rgba(91, 157, 255, .35);
  border-radius: 999px;
}
.hero h1 { margin: 0 0 18px; font-size: 44px; line-height: 1.25; letter-spacing: 1px; }
/* 标题里的关键词用蓝青渐变字，制造记忆点 */
.hero h1 em {
  font-style: normal;
  background: linear-gradient(92deg, #60a5fa 0%, #38bdf8 100%);
  -webkit-background-clip: text; background-clip: text; color: transparent;
}
.hero-sub { max-width: 640px; margin: 0 auto 32px; font-size: 15px; line-height: 1.85; color: #b6c2d6; }
.hero-actions { display: flex; gap: 14px; justify-content: center; margin-bottom: 40px; }
.btn { padding: 12px 28px; font-size: 14px; border-radius: 10px; text-decoration: none; transition: transform .15s, box-shadow .15s, opacity .15s; }
.btn:hover { opacity: .92; transform: translateY(-1px); }
.btn-primary { color: #fff; background: #3370ff; font-weight: 600; box-shadow: 0 8px 24px rgba(51, 112, 255, .35); }
.btn-ghost { color: #e2e8f0; border: 1px solid #475569; }
.hero-formats { display: flex; gap: 8px; justify-content: center; flex-wrap: wrap; max-width: 100%; }

/* ===== 格式标签 ===== */
.chip {
  display: inline-block; padding: 5px 14px; font-size: 12px;
  color: #93c5fd; background: rgba(91, 157, 255, .1); border: 1px solid rgba(91, 157, 255, .3);
  border-radius: 999px; font-family: ui-monospace, monospace; letter-spacing: .5px;
}

/* ===== 通用分节 ===== */
.section { padding: 84px 5vw; max-width: 1000px; margin: 0 auto; }

/* ===== 接入代码 + 支持格式（深色区块） ===== */
.how-section {
  max-width: none;
  background: linear-gradient(165deg, #0b1220 0%, #101c33 60%, #16294d 100%);
}
.how-grid {
  display: grid; grid-template-columns: 1fr 1fr; gap: 48px;
  max-width: 1000px; margin: 0 auto;
  align-items: start;
}

/* 代码框：mac 窗口样式 + 语法高亮 */
.how-code {
  background: rgba(8, 15, 30, .7);
  border: 1px solid rgba(148, 163, 184, .18);
  border-radius: 14px; overflow: hidden;
}
.code-head {
  display: flex; align-items: center; gap: 7px;
  padding: 12px 16px; border-bottom: 1px solid rgba(148, 163, 184, .15);
  background: rgba(148, 163, 184, .06);
}
.code-dot { width: 11px; height: 11px; border-radius: 50%; }
.dot-r { background: #ff5f57; }
.dot-y { background: #febc2e; }
.dot-g { background: #28c840; }
.code-name { margin-left: 6px; font-size: 12.5px; color: #94a3b8; font-family: ui-monospace, monospace; }
.code-body {
  margin: 0; padding: 20px 18px;
  font-size: 13px; line-height: 1.9; color: #e2e8f0;
  font-family: ui-monospace, SFMono-Regular, monospace;
  overflow-x: auto;
}
.c-key { color: #7dd3fc; }
.c-str { color: #fbbf24; }
.c-fn { color: #a5b4fc; }
.code-note {
  margin: 0; padding: 16px 18px;
  font-size: 13px; line-height: 1.8; color: #94a3b8;
  border-top: 1px solid rgba(148, 163, 184, .15);
}
.code-note strong { color: #cbd5e1; font-weight: 600; }
.code-note code {
  padding: 1px 6px; background: rgba(148, 163, 184, .16);
  color: #93c5fd; border-radius: 4px; font-size: 12px;
}

/* 支持格式：2×2 卡片 */
.fmt-title { margin: 0 0 18px; font-size: 18px; color: #e2e8f0; }
.fmt-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }
.fmt-card {
  padding: 18px 18px 16px;
  background: rgba(30, 41, 59, .5);
  border: 1px solid rgba(148, 163, 184, .18);
  border-radius: 12px;
  transition: border-color .18s, background .18s;
}
.fmt-card:hover { border-color: rgba(91, 157, 255, .5); background: rgba(30, 41, 59, .75); }
.fmt-card h4 { margin: 0 0 6px; font-size: 14.5px; color: #f1f5f9; }
.fmt-card p { margin: 0; font-size: 12.5px; line-height: 1.7; color: #93a3b8; }

/* ===== Demo 卡片：表单 + 说明收进一块，视觉上成组 ===== */
.demo-section { background: #f4f7fb; }
.demo-card {
  max-width: 920px; margin: 0 auto; padding: 40px 48px 36px;
  /* 内部用柔和的浅蓝渐变，不用纯白，避免与页面背景对比过硬 */
  background: linear-gradient(180deg, #fbfdff 0%, #f1f6ff 100%);
  border: 1px solid #c9d9f2; border-radius: 18px;
  box-shadow: 0 12px 36px rgba(51, 112, 255, .12);
}
/* 标题收进卡片当头部：左侧蓝色竖条 + 标题，与下面内容同属一块 */
.demo-title {
  display: flex; align-items: center; gap: 12px;
  margin: 0 0 24px; font-size: 24px; text-align: left; color: #1f2329;
}
.demo-title::before {
  content: ""; width: 5px; height: 22px; border-radius: 3px; background: #3370ff;
}

/* ===== Demo 表单 ===== */
.input-row { display: flex; gap: 12px; }
.input-row input {
  flex: 1; padding: 16px 18px; font-size: 15px;
  background: #fff; border: 1px solid #d3deef; border-radius: 10px; outline: none;
  transition: border-color .15s, box-shadow .15s;
}
.input-row input:focus { border-color: #3370ff; box-shadow: 0 0 0 3px rgba(51, 112, 255, .12); }
.input-row button {
  padding: 16px 40px; font-size: 15px; font-weight: 600; color: #fff; background: #3370ff;
  border: none; border-radius: 10px; cursor: pointer;
  transition: background .15s;
}
.input-row button:hover:not(:disabled) { background: #2a5fe0; }
.input-row button:disabled { background: #a9c6ff; cursor: not-allowed; }

/* 快捷示例 chips */
.sample-row { display: flex; align-items: center; gap: 10px; margin-top: 16px; font-size: 13.5px; color: #6b7c93; }
.sample-chip {
  padding: 6px 18px; font-size: 13px; color: #3370ff;
  background: #fff; border: 1px solid #c9d9f2; border-radius: 999px; cursor: pointer;
  transition: background .15s, border-color .15s;
}
.sample-chip:hover { background: rgba(51, 112, 255, .08); border-color: #3370ff; }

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
  padding: 30px 5vw;
  background: #0f172a;
}
.footer-inner {
  display: flex; align-items: center; justify-content: center; gap: 14px; flex-wrap: wrap;
  font-size: 13px; color: #94a3b8;
}
.footer-brand { font-weight: 700; color: #e2e8f0; text-decoration: none; letter-spacing: .5px; }
.footer-brand span { color: #5b9dff; }
.footer-tag { opacity: .8; }

/* ===== 窄屏适配 ===== */
@media (max-width: 720px) {
  .hero { padding: 72px 5vw 64px; }
  .hero h1 { font-size: 30px; }
  .nav-links { gap: 12px; }
  .nav-links a:not(.nav-github) { display: none; }
  .how-grid { grid-template-columns: 1fr; gap: 32px; }
  .demo-card { padding: 28px 22px; border-radius: 14px; }
  .demo-title { font-size: 20px; }
  .input-row { flex-direction: column; }
  .input-row button { padding: 14px; }
}
</style>
