import { fileURLToPath, URL } from 'node:url'
import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

export default defineConfig(({ mode }) => {
  const envDir = fileURLToPath(new URL('..', import.meta.url))
  const env = loadEnv(mode, envDir, '')
  const allowedHosts = (env.VITE_ALLOWED_HOSTS || '')
    .split(',')
    .map((value) => value.trim())
    .filter(Boolean)
  const rawApiPrefix = (env.VITE_API_PREFIX || '/api/v1').trim() || '/api/v1'
  const apiPrefix = `/${rawApiPrefix
    .trim()
    .replace(/^\/+/, '')
    .replace(/\/+$/, '')}`
  const rawAppBase = (env.VITE_APP_BASE || `/${env.VITE_APP_SLUG || 'app'}/app/`).trim()
  const appBase = `/${rawAppBase
    .replace(/^\/+/, '')
    .replace(/\/+$/, '')}/`
  const backendProxyTarget = env.BACKEND_PROXY_TARGET || 'http://127.0.0.1:9095'

  return {
    envDir,
    base: appBase === "//" ? "/" : appBase,
    plugins: [react(), tailwindcss()],
    resolve: {
      alias: {
        'chat-components': fileURLToPath(
          new URL('../packages/chat-components/src/index.ts', import.meta.url),
        ),
        'chat-component-types': fileURLToPath(
          new URL('../packages/chat-component-types/src/index.ts', import.meta.url),
        ),
      },
      dedupe: ['react', 'react-dom'],
      preserveSymlinks: true,
    },
    server: {
      host: env.VITE_DEV_SERVER_HOST || '0.0.0.0',
      port: 3100,
      allowedHosts,
      proxy: {
        [apiPrefix]: {
          target: backendProxyTarget,
          changeOrigin: true,
          secure: false,
        },
        '/wiki': {
          target: 'http://127.0.0.1:8008',
          changeOrigin: true,
          rewrite: (path) => path.replace(/^\/wiki/, ''),
        },
      },
    },
  }
})
