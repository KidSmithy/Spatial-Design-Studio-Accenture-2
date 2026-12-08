import path from 'path';
import { defineConfig, loadEnv } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, path.resolve(__dirname, '..'), '');
  const backendUrl = env.VITE_BACKEND_URL || 'http://localhost:8000';

  return {
    envDir: '..',
    plugins: [react()],
    server: {
      port: 5173,
      proxy: {
        '/api': {
          target: backendUrl,
          changeOrigin: true,
          secure: true,
        },
        '/media': {
          target: backendUrl,
          changeOrigin: true,
          secure: true,
        },
      },
    },
  };
});
