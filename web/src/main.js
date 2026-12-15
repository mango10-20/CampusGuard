import { createApp } from 'vue'
import { createPinia } from 'pinia'
import ElementPlus from 'element-plus'
import 'element-plus/dist/index.css'
import App from './App.vue'
import router from './router'
import './styles/index.css'

const app = createApp(App)
// 先装 Pinia，路由守卫与请求拦截器里才能取到 auth store
app.use(createPinia())
app.use(router)
app.use(ElementPlus)
app.mount('#app')
