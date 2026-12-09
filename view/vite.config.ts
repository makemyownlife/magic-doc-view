import { readFileSync } from 'node:fs'
import { type Plugin, defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// MPA 双入口：index.html（首页，?url= 一站式预览） + preview.html（gateway /preview 渲染的模板）
const r = (p: string) => new URL(p, import.meta.url).pathname

// dev 下未知路径 → 原地渲染插画错误页（地址栏保持原路径不变），避免 vite 原生的
// 白板 "HTTP ERROR 404"。与生产 gateway 的 404 兜底行为一致。
// 只拦"浏览器页面导航"（Accept: text/html 且非 .html 结尾），不影响模块加载与代理前缀。
function errorPageFallback(): Plugin {
  return {
    name: 'docview-error-page-fallback',
    configureServer(server) {
      const errorHtmlPath = r('public/error.html')
      server.middlewares.use((req, res, next) => {
        // req.url 含查询串，路径判断必须先剥掉：否则 /preview.html?task_id=.. 结尾是
        // 签名哈希，endsWith('.html') 不成立，会被误拦渲染错误页
        const url = (req.url ?? '').split('?')[0]
        if (req.method !== 'GET' || !req.headers.accept?.includes('text/html')) return next()
        if (url === '/' || url.endsWith('.html') || /^\/(api|preview|static)\//.test(url)) return next()
        try {
          res.statusCode = 404
          res.setHeader('Content-Type', 'text/html; charset=utf-8')
          res.end(readFileSync(errorHtmlPath, 'utf-8'))
        } catch {
          next()
        }
      })
    },
  }
}

export default defineConfig(({ command }) => ({
  // dev 下用 / 根路径（分离调试时首页在 http://localhost:5173/ 直接可开）；
  // build 时必须 /static/：产物拷贝到 gateway/static/，由 gateway 的 /static 路由
  // （nest_service ServeDir）对外提供，页面里的资源引用形如 /static/assets/xxx.js
  base: command === 'build' ? '/static/' : '/',
  // MPA：dev 下让 vite 直接服务 preview.html（默认 spa 模式只认 index.html，会 404）
  appType: 'mpa',
  plugins: [vue(), errorPageFallback()],
  build: {
    rollupOptions: {
      input: {
        index: r('index.html'),
        preview: r('preview.html'),
      },
    },
  },
  server: {
    proxy: {
      // dev 下整条链路都留在 vite:5173 同源（首页建任务、预览页跳转都不离开本源），
      // 由代理转发给 allinone 的 gateway；8094 入口仅在 allinone 一体化部署时直接使用。
      // dev base 为 /，vite 自身模块在 /src、/@ 下，/api /preview /static 可安全代理
      '/api': 'http://127.0.0.1:8094',
      // '^/preview/' 是正则写法：只代理签发的 /preview/{task_id}，
      // 不能用 '/preview' 前缀——会把 vite 自己服务的 /preview.html 也转发给 gateway
      '^/preview/': 'http://127.0.0.1:8094',
      '/static': 'http://127.0.0.1:8094',
    },
  },
}))
