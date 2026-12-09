import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// MPA 双入口：index.html（首页，?url= 一站式预览） + preview.html（gateway /preview 渲染的模板）
const r = (p: string) => new URL(p, import.meta.url).pathname

export default defineConfig(({ command }) => ({
  // dev 下用 / 根路径（分离调试时首页在 http://localhost:5173/ 直接可开）；
  // build 时必须 /static/：产物拷贝到 gateway/static/，由 gateway 的 /static 路由
  // （nest_service ServeDir）对外提供，页面里的资源引用形如 /static/assets/xxx.js
  base: command === 'build' ? '/static/' : '/',
  plugins: [vue()],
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
      '/preview': 'http://127.0.0.1:8094',
      '/static': 'http://127.0.0.1:8094',
    },
  },
}))
