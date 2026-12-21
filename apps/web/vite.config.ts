import { svelte } from '@sveltejs/vite-plugin-svelte';
import { defineConfig } from 'vite';

export default defineConfig({
  base: '/app/',
  plugins: [svelte()],
  server: { host: '127.0.0.1', fs: { allow: ['.', '../../packages/investkitchen-client'] } },
});
