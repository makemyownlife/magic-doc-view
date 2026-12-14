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

// 支持格式（按本项目实际能力归类，不列未实现的类型；icon 对应下方 SVG 图标 id）
const FORMATS = [
  { icon: 'doc', title: '办公文档', types: 'Word / PPT / WPS / LibreOffice' },
  { icon: 'sheet', title: '表格文档', types: 'Excel · 宽表不切分' },
  { icon: 'pdf', title: 'PDF 文档', types: '原样直通 · 流式下发' },
  { icon: 'ofd', title: '版式文档', types: 'OFD · 纯前端渲染' },
]

// 三步接入流程（图形化展示任务流转：提交 → 转码 → 预览）
const STEPS = [
  { icon: 'link', title: '提交文件链接', desc: '带签名调用建任务接口，业务系统只需一个 URL' },
  { icon: 'gear', title: '服务端转码', desc: 'worker 拉取队列任务，LibreOffice 转为可预览格式' },
  { icon: 'shield', title: '签发预览地址', desc: 'gateway 验签下发，前端 pdf.js 流式渲染' },
]

// Hero 右侧窗口上的格式标签（收在一条 dock 上，贴住窗口右缘，不再散落）
// 每枚标签配一枚区分性图标：文档/表格/演示/版式各不同，避免一排同款图标看着重复
const BADGES = [
  { label: 'DOCX', cls: 'badge-blue', icon: 'doc' },
  { label: 'XLSX', cls: 'badge-green', icon: 'sheet' },
  { label: 'PPTX', cls: 'badge-orange', icon: 'slide' },
  { label: 'PDF', cls: 'badge-red', icon: 'pdf' },
  { label: 'OFD', cls: 'badge-violet', icon: 'ofd' },
]

// 标签图标（viewBox 0 0 24 24，stroke 用 currentColor）
const CHIP_ICONS: Record<string, string> = {
  doc: '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5"/><path d="M8.5 13h7M8.5 16.5h4.5"/>',
  sheet: '<rect x="3.5" y="4.5" width="17" height="15" rx="2"/><path d="M3.5 9.5h17M3.5 14.5h17M9.5 9.5v10"/>',
  slide: '<rect x="3.5" y="4.5" width="17" height="11" rx="2"/><path d="M12 15.5v4M8.5 19.5h7"/>',
  pdf: '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5"/><path d="M8 17c2.2-3 3.3-4.5 4-4.5.9 0 .9 1.6 0 2.2-.9.6-2.4.5-4 2.3"/>',
  ofd: '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5"/><circle cx="12" cy="14.5" r="2.5"/>',
}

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
        <a href="#formats">格式</a>
        <a href="#demo">在线演示</a>
        <a :href="REPO_URL" target="_blank" rel="noopener">GitHub</a>
      </div>
    </nav>

    <!-- ========== Hero：左文案 + 右预览窗口 mockup ========== -->
    <header id="hero" class="hero">
      <!-- 装饰背景：网格 + 双色光晕 -->
      <div class="hero-bg" aria-hidden="true">
        <i class="glow glow-blue"></i>
        <i class="glow glow-cyan"></i>
        <i class="grid"></i>
      </div>

      <div class="hero-inner">
        <div class="hero-copy">
          <p class="hero-kicker">Self-hosted · 开箱即用</p>
          <h1>开箱即用的<em>文档在线预览</em></h1>
          <p class="hero-sub">
            Word、Excel、PPT、PDF、OFD 主流文档全支持：粘贴文件链接，浏览器打开即看，
            无需下载、无需安装任何插件。部署一个服务，业务系统全部接入。
          </p>
          <div class="hero-actions">
            <a class="btn btn-primary" href="#demo">开始体验</a>
            <a class="btn btn-ghost" :href="REPO_URL" target="_blank" rel="noopener">查看接入说明</a>
          </div>
        </div>

        <!-- 右侧图形：仿预览窗口（浏览器头 + pdf.js 工具栏 + 文档页）+ 贴住窗口右缘的格式 dock -->
        <div class="hero-visual" aria-hidden="true">
          <div class="mock-window">
            <div class="mock-head">
              <span class="code-dot dot-r"></span>
              <span class="code-dot dot-y"></span>
              <span class="code-dot dot-g"></span>
              <span class="mock-url">magic-doc-view/preview</span>
            </div>
            <div class="mock-toolbar">
              <span class="tb-ic">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">
                  <path d="M5 12h14M12 5l-7 7 7 7" />
                </svg>
              </span>
              <span class="tb-ic">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">
                  <path d="M19 12H5M12 5l7 7-7 7" />
                </svg>
              </span>
              <span class="tb-ic">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">
                  <circle cx="11" cy="11" r="7" /><path d="m20 20-3.5-3.5" />
                </svg>
              </span>
              <span class="tb-ic">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">
                  <path d="M12 3v12M8 11l4 4 4-4M5 19h14" />
                </svg>
              </span>
              <span class="tb-sep"></span>
              <span class="tb-pages">3 / 12</span>
            </div>
            <div class="mock-page">
              <i class="ln ln-title"></i>
              <i class="ln" style="width: 88%"></i>
              <i class="ln" style="width: 94%"></i>
              <i class="ln" style="width: 72%"></i>
              <div class="mock-table"><span class="mt-head"></span></div>
              <i class="ln" style="width: 90%"></i>
              <i class="ln" style="width: 58%"></i>
              <i class="ln ln-img"></i>
            </div>
          </div>

          <!-- 格式 dock：整列贴在窗口右侧沟槽里，每枚标签自带区分性图标 -->
          <div class="fmt-dock">
            <span v-for="b in BADGES" :key="b.label" class="fmt-chip" :class="b.cls">
              <svg class="chip-ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" v-html="CHIP_ICONS[b.icon]" />
              {{ b.label }}
            </span>
          </div>
        </div>
      </div>
    </header>

    <!-- ========== 三步接入流程 ========== -->
    <section id="how" class="section how-section">
      <h2 class="sec-title">三步接入</h2>
      <p class="sec-sub">从文件地址到可预览页面，整条链路服务端闭环</p>
      <div class="steps">
        <div v-for="(s, i) in STEPS" :key="s.title" class="step-card">
          <span class="step-icon">
            <!-- 图标：link / gear / shield，stroke 风格与整体气质一致 -->
            <svg v-if="s.icon === 'link'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
              <path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71" />
              <path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71" />
            </svg>
            <svg v-else-if="s.icon === 'gear'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
              <circle cx="12" cy="12" r="3" />
              <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09a1.65 1.65 0 0 0-1-1.51 1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09a1.65 1.65 0 0 0 1.51-1 1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z" />
            </svg>
            <svg v-else viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
              <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
              <path d="m9 12 2 2 4-4" />
            </svg>
          </span>
          <h3>{{ s.title }}</h3>
          <p>{{ s.desc }}</p>
          <span v-if="i < STEPS.length - 1" class="step-arrow" aria-hidden="true"></span>
          <span class="step-no">{{ i + 1 }}</span>
        </div>
      </div>
    </section>

    <!-- ========== 支持格式 ========== -->
    <section id="formats" class="section formats-section">
      <h2 class="sec-title">支持格式</h2>
      <p class="sec-sub">办公、表格、版式文档一类不落，宽表与 OFD 各有专门路线</p>
      <div class="fmt-grid">
        <div v-for="f in FORMATS" :key="f.title" class="fmt-card">
          <span class="fmt-icon" :class="`icon-${f.icon}`">
            <!-- 图标：文档 / 表格 / PDF / OFD 印章 -->
            <svg v-if="f.icon === 'doc'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
              <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
              <path d="M14 2v6h6" />
              <path d="M8 13h8M8 17h5" />
            </svg>
            <svg v-else-if="f.icon === 'sheet'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
              <rect x="3" y="3" width="18" height="18" rx="2" />
              <path d="M3 9h18M3 15h18M9 3v18M15 3v18" />
            </svg>
            <svg v-else-if="f.icon === 'pdf'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
              <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
              <path d="M14 2v6h6" />
              <path d="M8 15v3h1.5a1.5 1.5 0 0 0 0-3H8zm5 0v3h1.5a1.5 1.5 0 0 0 0-3H13z" />
            </svg>
            <svg v-else viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
              <circle cx="12" cy="9" r="5" />
              <path d="M8.5 13.5 7 21l5-2.5L17 21l-1.5-7.5" />
            </svg>
          </span>
          <h4>{{ f.title }}</h4>
          <p>{{ f.types }}</p>
        </div>
      </div>
    </section>

    <!-- ========== Demo Lab ========== -->
    <section id="demo" class="section demo-section">
      <div class="demo-card">
        <h2 class="demo-title">在线演示</h2>
        <p class="demo-hint">粘贴任意文档地址（docx / xlsx / pptx / pdf / ofd），新窗口打开预览</p>

        <form class="input-row" @submit.prevent="openPreviewDemo">
          <input
            v-model="inputUrl"
            type="text"
            placeholder="https://javayong.cn/pics/1.pptx"
          />
          <button type="submit" :disabled="!inputUrl.trim()">预览</button>
        </form>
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
/* 底色与页脚同色：内容不足一屏时，页脚下方露出的也是浅色而非花底 */
body { margin: 0; background: #f4f7fc; font-family: system-ui, -apple-system, sans-serif; }
</style>

<style scoped>
.mdv-home { color: #1f2329; }

/* ===== 导航 ===== */
.nav {
  position: sticky; top: 0; z-index: 20;
  display: flex; align-items: center; justify-content: space-between;
  padding: 12px 5vw;
  background: rgba(255, 255, 255, .8); backdrop-filter: blur(8px);
  border-bottom: 1px solid rgba(148, 163, 184, .25);
}
.brand { font-weight: 700; font-size: 16px; color: #1e293b; text-decoration: none; letter-spacing: .5px; }
.brand span { color: #3370ff; }
.nav-links { display: flex; gap: 22px; }
.nav-links a { font-size: 13.5px; color: #64748b; text-decoration: none; transition: color .15s; }
.nav-links a:hover { color: #1e293b; }

/* ===== Hero ===== */
.hero {
  position: relative; overflow: hidden;
  padding: 72px 5vw 72px;
  background: linear-gradient(165deg, #eef4ff 0%, #f4f8ff 50%, #eaf6f8 100%);
  color: #1e293b; text-align: center;
}
/* 装饰背景层：双色光晕 + 细网格，纯 CSS 不引资源 */
.hero-bg { position: absolute; inset: 0; pointer-events: none; }
.hero-bg .glow { position: absolute; border-radius: 50%; filter: blur(90px); opacity: .3; }
.glow-blue { width: 480px; height: 480px; left: -120px; top: -160px; background: #93c5fd; }
.glow-cyan { width: 420px; height: 420px; right: -100px; bottom: -180px; background: #67e8f9; opacity: .22; }
.hero-bg .grid {
  position: absolute; inset: 0;
  background-image:
    linear-gradient(rgba(100, 116, 139, .1) 1px, transparent 1px),
    linear-gradient(90deg, rgba(100, 116, 139, .1) 1px, transparent 1px);
  background-size: 44px 44px;
  /* 上下淡出，只在中部露出若隐若现的网格 */
  mask-image: radial-gradient(ellipse 75% 65% at 50% 40%, #000 30%, transparent 75%);
  -webkit-mask-image: radial-gradient(ellipse 75% 65% at 50% 40%, #000 30%, transparent 75%);
}
.hero-inner {
  position: relative; z-index: 1;
  display: grid; grid-template-columns: 1.05fr .95fr; gap: 48px;
  max-width: 1140px; margin: 0 auto; align-items: center;
  text-align: left;
}
.hero-copy { text-align: left; }

.hero-kicker {
  display: inline-block; margin: 0 0 16px; padding: 6px 16px;
  font-size: 12px; letter-spacing: 2px; color: #2563eb;
  background: rgba(51, 112, 255, .08); border: 1px solid rgba(51, 112, 255, .3);
  border-radius: 999px;
}
.hero h1 { margin: 0 0 14px; font-size: 40px; line-height: 1.25; letter-spacing: 1px; color: #0f172a; }
/* 标题里的关键词用蓝青渐变字，制造记忆点 */
.hero h1 em {
  font-style: normal;
  background: linear-gradient(92deg, #2563eb 0%, #0891b2 100%);
  -webkit-background-clip: text; background-clip: text; color: transparent;
}
.hero-sub { max-width: 520px; margin: 0 0 28px; font-size: 15px; line-height: 1.85; color: #475569; }
.hero-actions { display: flex; gap: 14px; }
.btn { padding: 12px 28px; font-size: 14px; border-radius: 10px; text-decoration: none; transition: transform .15s, box-shadow .15s, opacity .15s; }
.btn:hover { opacity: .92; transform: translateY(-1px); }
.btn-primary { color: #fff; background: linear-gradient(135deg, #3370ff 0%, #2a5fe0 100%); font-weight: 600; box-shadow: 0 8px 24px rgba(51, 112, 255, .3); }
.btn-ghost { color: #334155; background: #fff; border: 1px solid #cbd5e1; box-shadow: 0 2px 8px rgba(15, 23, 42, .06); }

/* Hero 右侧：预览窗口 mockup + 右侧一列格式标签
   右侧留出 104px 沟槽给 dock，标签整列贴在窗口外侧，不压住窗口内容 */
.hero-visual { position: relative; padding-right: 104px; }
.mock-window {
  border: 1px solid rgba(148, 163, 184, .35);
  background: #fff;
  border-radius: 14px; overflow: hidden;
  box-shadow: 0 24px 60px rgba(51, 65, 85, .18);
}
.mock-head {
  display: flex; align-items: center; gap: 7px;
  padding: 10px 14px;
  background: #f1f5f9;
  border-bottom: 1px solid #e2e8f0;
}
.mock-url {
  margin-left: 8px; padding: 3px 12px; font-size: 11px;
  color: #64748b; font-family: ui-monospace, monospace;
  background: #fff; border: 1px solid #e2e8f0; border-radius: 999px;
}
.code-dot { width: 10px; height: 10px; border-radius: 50%; flex: none; }
.dot-r { background: #ff5f57; }
.dot-y { background: #febc2e; }
.dot-g { background: #28c840; }
/* 仿 pdf.js 工具栏：几个真实感的小图标 + 页码 */
.mock-toolbar {
  display: flex; align-items: center; gap: 4px;
  padding: 7px 14px;
  background: #f8fafc;
  border-bottom: 1px solid #eef2f7;
}
.tb-ic {
  display: inline-flex; align-items: center; justify-content: center;
  width: 22px; height: 22px; border-radius: 6px; color: #94a3b8;
}
.tb-ic svg { width: 14px; height: 14px; }
.tb-sep { width: 1px; height: 14px; margin: 0 6px; background: #e2e8f0; }
.tb-pages { margin-left: auto; font-size: 11px; color: #94a3b8; font-family: ui-monospace, monospace; }
/* 文档页：标题行 + 正文行 + 一块表格 + 一块"图片"，模拟渲染中的页面 */
.mock-page { padding: 18px 20px 22px; }
.ln { display: block; height: 8px; border-radius: 4px; background: #e8eef6; margin-bottom: 9px; }
.ln-title { width: 46%; height: 12px; background: rgba(51, 112, 255, .4); }
.ln-gap { margin-top: 14px; }
.ln-img {
  height: 52px; margin: 14px 0 2px;
  border-radius: 8px;
  background: linear-gradient(135deg, rgba(51, 112, 255, .16), rgba(8, 145, 178, .16)), #eef4fb;
}
/* 表格块：网格线 + 表头行，暗示表格类文档的行列预览 */
.mock-table {
  height: 58px; margin: 14px 0 12px;
  border: 1px solid #e2e8f0; border-radius: 8px; overflow: hidden;
  background-color: #fff;
  background-image:
    linear-gradient(to right, #eef2f8 1px, transparent 1px),
    linear-gradient(to bottom, #eef2f8 1px, transparent 1px);
  background-size: 38px 100%, 100% 19px;
}
.mt-head { display: block; height: 19px; background: rgba(51, 112, 255, .1); border-bottom: 1px solid #e2e8f0; }
/* 格式 dock：整列贴在窗口右侧沟槽里，不再各自分散漂浮、也不再压住窗口内容 */
.fmt-dock {
  position: absolute; right: 0; top: 50%;
  transform: translateY(-50%);
  display: flex; flex-direction: column; gap: 6px;
  padding: 9px 8px;
  border-radius: 14px;
  background: rgba(255, 255, 255, .82);
  border: 1px solid rgba(148, 163, 184, .28);
  box-shadow: 0 16px 36px rgba(51, 65, 85, .14);
  backdrop-filter: blur(8px);
  -webkit-backdrop-filter: blur(8px);
  animation: floaty 5s ease-in-out infinite;
}
/* 单枚标签：图标 + 扩展名一体，等宽对齐成一列 */
.fmt-chip {
  display: inline-flex; align-items: center; justify-content: flex-start; gap: 6px;
  width: 78px; padding: 5px 8px;
  border-radius: 8px; color: #fff;
  font-size: 11.5px; font-weight: 600; letter-spacing: .4px;
  box-shadow: 0 3px 8px rgba(51, 65, 85, .14);
}
.chip-ic { width: 13px; height: 13px; flex: none; opacity: .92; }
.badge-blue   { background: #3370ff; }
.badge-green  { background: #0e9f6e; }
.badge-orange { background: #e8833a; }
.badge-red    { background: #e5484d; }
.badge-violet { background: #8b5cf6; }
@keyframes floaty {
  0%, 100% { transform: translateY(-50%); }
  50% { transform: translateY(calc(-50% - 7px)); }
}

/* ===== 通用分节 ===== */
.section { padding: 56px 5vw; max-width: 1000px; margin: 0 auto; }
.sec-title { margin: 0 0 8px; font-size: 24px; color: #0f172a; text-align: center; }
.sec-sub { margin: 0 0 36px; font-size: 13.5px; color: #64748b; text-align: center; }

/* ===== 三步接入流程 ===== */
.how-section { max-width: none; background: #fff; }
.steps {
  display: grid; grid-template-columns: repeat(3, 1fr); gap: 18px;
  max-width: 1000px; margin: 0 auto;
}
.step-card {
  position: relative;
  padding: 26px 22px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 14px; text-align: center;
  transition: transform .18s, box-shadow .18s, border-color .18s;
}
.step-card:hover { transform: translateY(-4px); border-color: rgba(51, 112, 255, .4); box-shadow: 0 10px 28px rgba(51, 65, 85, .1); }
.step-icon {
  display: inline-flex; align-items: center; justify-content: center;
  width: 52px; height: 52px; margin-bottom: 14px;
  border-radius: 14px; color: #2563eb;
  background: rgba(51, 112, 255, .1);
}
.step-icon svg { width: 26px; height: 26px; }
.step-card h3 { margin: 0 0 8px; font-size: 16px; color: #0f172a; }
.step-card p { margin: 0; font-size: 13px; line-height: 1.75; color: #64748b; }
/* 卡片间的虚线连接（最后一根不画） */
.step-arrow {
  position: absolute; top: 50px; right: -18px; width: 18px; height: 2px;
  background-image: linear-gradient(90deg, rgba(51, 112, 255, .55) 50%, transparent 50%);
  background-size: 8px 2px;
}
/* 序号角标 */
.step-no {
  position: absolute; top: 14px; right: 16px;
  font-size: 12px; font-weight: 700; color: rgba(51, 112, 255, .45);
}

/* ===== 支持格式：带图标卡片 ===== */
.formats-section { background: #f4f7fc; }
.fmt-grid {
  display: grid; grid-template-columns: repeat(4, 1fr); gap: 16px;
}
.fmt-card {
  padding: 22px 18px 20px;
  background: #fff;
  border: 1px solid #e2e8f0;
  border-radius: 12px; text-align: center;
  box-shadow: 0 2px 10px rgba(51, 65, 85, .05);
  transition: border-color .18s, box-shadow .18s, transform .18s;
}
.fmt-card:hover { border-color: rgba(51, 112, 255, .4); box-shadow: 0 10px 28px rgba(51, 65, 85, .1); transform: translateY(-4px); }
.fmt-icon {
  display: inline-flex; align-items: center; justify-content: center;
  width: 48px; height: 48px; margin-bottom: 12px;
  border-radius: 12px;
}
.fmt-icon svg { width: 26px; height: 26px; }
/* 四类格式各配一个主题色（与悬浮徽章色一致） */
.icon-doc   { color: #3370ff; background: rgba(51, 112, 255, .1); }
.icon-sheet { color: #0e9f6e; background: rgba(14, 159, 110, .1); }
.icon-pdf   { color: #e5484d; background: rgba(229, 72, 77, .1); }
.icon-ofd   { color: #8b5cf6; background: rgba(139, 92, 246, .1); }
.fmt-card h4 { margin: 0 0 6px; font-size: 14.5px; color: #0f172a; }
.fmt-card p { margin: 0; font-size: 12.5px; line-height: 1.7; color: #64748b; }

/* ===== Demo 卡片 ===== */
.demo-section {
  /* 撑满全宽（覆盖 .section 的限宽居中），浅色渐变才能与上下区块无缝衔接 */
  max-width: none;
  background: linear-gradient(180deg, #eef4ff 0%, #f4f7fc 100%);
}
.demo-card {
  max-width: 920px; margin: 0 auto; padding: 32px 40px 30px;
  background: #fff;
  border: 1px solid #e2e8f0; border-radius: 18px;
  box-shadow: 0 12px 36px rgba(51, 65, 85, .1);
}
/* 标题收进卡片当头部：左侧蓝色竖条 + 标题，与下面内容同属一块 */
.demo-title {
  display: flex; align-items: center; gap: 12px;
  margin: 0 0 6px; font-size: 22px; text-align: left; color: #0f172a;
}
.demo-title::before {
  content: ""; width: 5px; height: 20px; border-radius: 3px; background: #3370ff;
}
.demo-hint { margin: 0 0 18px; font-size: 13px; color: #64748b; }

/* ===== Demo 表单 ===== */
.input-row { display: flex; gap: 12px; }
.input-row input {
  flex: 1; padding: 14px 16px; font-size: 15px;
  background: #f8fafc;
  border: 1px solid #cbd5e1; border-radius: 10px; outline: none;
  color: #1e293b;
  transition: border-color .15s, box-shadow .15s, background .15s;
}
.input-row input::placeholder { color: #94a3b8; }
.input-row input:focus { border-color: #3370ff; background: #fff; box-shadow: 0 0 0 3px rgba(51, 112, 255, .15); }
.input-row button {
  padding: 14px 36px; font-size: 15px; font-weight: 600; color: #fff;
  background: linear-gradient(135deg, #3370ff 0%, #2a5fe0 100%);
  border: none; border-radius: 10px; cursor: pointer;
  box-shadow: 0 6px 18px rgba(51, 112, 255, .3);
  transition: transform .15s;
}
.input-row button:hover:not(:disabled) { transform: translateY(-1px); }
.input-row button:disabled { background: #b6cdf6; cursor: not-allowed; box-shadow: none; }

/* ===== 页脚 ===== */
.footer { padding: 30px 5vw; background: #f4f7fc; border-top: 1px solid #e2e8f0; }
.footer-inner {
  display: flex; align-items: center; justify-content: center; gap: 14px; flex-wrap: wrap;
  font-size: 13px; color: #64748b;
}
.footer-brand { font-weight: 700; color: #1e293b; text-decoration: none; letter-spacing: .5px; }
.footer-brand span { color: #3370ff; }
.footer-tag { opacity: .8; }

/* ===== 窄屏适配 ===== */
@media (max-width: 900px) {
  .hero-inner { grid-template-columns: 1fr; gap: 56px; text-align: center; }
  .hero-copy { text-align: center; }
  .hero-sub { margin-left: auto; margin-right: auto; }
  .hero-actions { justify-content: center; }
  /* 窄屏下格式 dock 隐藏，避免溢出裁切 */
  .hero-visual { padding-right: 0; }
  .fmt-dock { display: none; }
  .steps { grid-template-columns: 1fr; }
  .step-arrow { display: none; }
  .fmt-grid { grid-template-columns: repeat(2, 1fr); }
  .nav-links { display: none; }
}
@media (max-width: 720px) {
  .hero { padding: 56px 5vw 56px; }
  .hero h1 { font-size: 26px; }
  .demo-card { padding: 28px 22px; border-radius: 14px; }
  .demo-title { font-size: 20px; }
  .input-row { flex-direction: column; }
  .input-row button { padding: 14px; }
}
@media (max-width: 480px) {
  /* 特窄屏下格式卡改单列，避免文字挤压 */
  .fmt-grid { grid-template-columns: 1fr; }
}
</style>
