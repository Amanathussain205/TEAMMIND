import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// During development the API runs separately (uvicorn, port 8000); these paths are passed on to it.
const api = ['/auth', '/chat', '/chats', '/messages', '/voice', '/documents', '/profile', '/preferences',
  '/gaps', '/insights', '/requests', '/health']

export default defineConfig({
  plugins: [react()],
  server: { proxy: Object.fromEntries(api.map(path => [path, 'http://127.0.0.1:8000'])) },
  build: { chunkSizeWarningLimit: 700 }, // three.js is one large file, loaded only for the opening scene
})
