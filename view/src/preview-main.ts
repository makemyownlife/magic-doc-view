import { createApp } from 'vue'
import PreviewPage from './components/PreviewPage.vue'

// 预览页入口（preview.html）：gateway /preview/{task_id} 渲染的模板
createApp(PreviewPage).mount('#app')
