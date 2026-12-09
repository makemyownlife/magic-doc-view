import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// base 固定为 /static/：构建产物拷贝到 gateway/static/，由 gateway 的 /static 路由
// （nest_service ServeDir）对外提供，index.html 里的资源引用形如 /static/assets/xxx.js。
export default defineConfig({
  base: '/static/',
  plugins: [vue()],
  server: {
    proxy: {
      // 本地 dev（npm run dev）时把 API 请求代理到本地 gateway
      '/api': 'http://127.0.0.1:8094',
    },
  },
})
