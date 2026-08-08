import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import path from 'path'

const backendTarget = process.env.VITE_BACKEND_URL ?? 'http://127.0.0.1:18481'

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      '@': path.resolve(__dirname, './src'),
    },
  },
  server: {
    host: '127.0.0.1',
    port: 18473,
    strictPort: true,
    proxy: { '/api': { target: backendTarget, changeOrigin: true } },
  },
  build: {
    outDir: 'dist',
    sourcemap: process.env.VITE_BUILD_SOURCEMAP === 'true',
  },
})
