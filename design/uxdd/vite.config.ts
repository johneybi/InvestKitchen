import { svelte } from '@sveltejs/vite-plugin-svelte';
import { defineConfig } from 'vite';

export default defineConfig({
  plugins: [svelte()],
  build: { rollupOptions: { input: ['index.html', 'flow.html'] } },
  envDir: false,
  publicDir: false,
  server: {
    host: 'localhost',
    port: 5177,
    strictPort: true,
    fs: { allow: ['.'] },
  },
  preview: { host: 'localhost', port: 4177, strictPort: true },
});
