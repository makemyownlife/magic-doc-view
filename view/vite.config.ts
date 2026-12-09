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
  // 不配 proxy：页面通过 .env.* 的 VITE_API_BASE 直连 gateway（跨域，gateway CORS 已放开），
  // 与 douyin-assistant/douyin-agent 的前后端交互方式一致
}))
