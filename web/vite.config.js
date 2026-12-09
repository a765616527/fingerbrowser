import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// The build goes straight into the Python package, which serves it.
export default defineConfig({
  plugins: [vue()],
  build: {
    outDir: '../fbrowser/static',
    emptyOutDir: true,
    chunkSizeWarningLimit: 2000,
  },
  server: {
    proxy: {
      '/api': 'http://127.0.0.1:50326',
      '/status': 'http://127.0.0.1:50326',
    },
  },
})
