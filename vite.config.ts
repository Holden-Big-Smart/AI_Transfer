import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react(), tailwindcss()],
  build: {
    rolldownOptions: {
      output: {
        manualChunks(id: string) {
          if (id.includes('node_modules')) {
            if (id.includes('@xyflow/react')) return 'vendor-xyflow';
            if (id.includes('lucide-react')) return 'vendor-icons';
            if (id.includes('react-router-dom') || id.includes('react-dom') || id.includes('/react/')) {
              return 'vendor-react';
            }
            return 'vendor-misc';
          }
          return undefined;
        },
      },
    },
  },
  server: {
    watch: {
      ignored: [
        '**/tools/**',
        '**/_cloud_server_ref/**',
        '**/dist/**',
        '**/logs/**',
        '**/输出/**',
        '**/*.tar.gz',
        '**/*.log',
        '**/__pycache__/**',
      ],
    },
    proxy: {
      '/api': {
        target: 'https://www.dacsmy.online:8443',
        changeOrigin: true,
        ws: true,
        secure: false,
        timeout: 600000,
        proxyTimeout: 600000,
      }
    }
  }
})