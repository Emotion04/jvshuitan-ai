import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// https://vite.dev/config/
export default defineConfig({
  plugins: [vue()],
  server: {
    host: '0.0.0.0',
    port: 5160,
    allowedHosts: 'all',
    proxy: {
      '/chat': {
        target: 'http://127.0.0.1:5005',
        changeOrigin: true,
      },
      '/cancel': {
        target: 'http://127.0.0.1:5005',
        changeOrigin: true,
      },
      '^/admin/(scheduler|sync|query|search|count|stats|hot-window|aggregates|health)': {
        target: 'http://127.0.0.1:5005',
        changeOrigin: true,
      },
      '/sessions': {
        target: 'http://127.0.0.1:5005',
        changeOrigin: true,
      },
    },
  },
  build: {
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (id.includes('node_modules/naive-ui') || id.includes('node_modules/vueuc') || id.includes('node_modules/vooks')) {
            return 'naive-ui'
          }
          if (id.includes('node_modules/vue') || id.includes('node_modules/pinia') || id.includes('node_modules/vue-router')) {
            return 'vue-vendor'
          }
          if (id.includes('node_modules/markdown-it') || id.includes('node_modules/dompurify') || id.includes('node_modules/html-to-image')) {
            return 'content-utils'
          }
        },
      },
    },
  },
})
