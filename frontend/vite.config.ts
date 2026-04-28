import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import electron from 'vite-plugin-electron/simple'
import { resolve } from 'path'

export default defineConfig({
  plugins: [
    vue(),
    electron({
      main: {
        // 主进程入口
        entry: 'electron/main.ts',
      },
      preload: {
        // 预加载脚本入口
        input: 'electron/preload.ts',
      },
      // 支持在渲染进程中使用 Node.js API
      renderer: {},
    }),
  ],
  resolve: {
    alias: {
      '@': resolve(__dirname, 'src')
    }
  },
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: true
      },
      '/ws': {
        target: 'ws://localhost:8000',
        ws: true
      }
    }
  },
  build: {
    // 确保资源路径正确
    assetsDir: 'assets',
    rollupOptions: {
      output: {
        // 主要输出为 CJS
        format: 'cjs',
        // 分离 chunk 以优化加载 (Vite 8.x 仅支持函数形式)
        manualChunks: (id: string) => {
          if (id.includes('element-plus')) {
            return 'element-plus'
          }
          if (id.includes('vue') || id.includes('vue-router') || id.includes('pinia')) {
            return 'vue-vendor'
          }
        }
      }
    }
  }
})