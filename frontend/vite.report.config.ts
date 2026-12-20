import { fileURLToPath } from 'node:url';
import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';
import { reportArtifacts } from './scripts/reports/volume-price/artifacts.ts';

export default defineConfig({
  envDir: false,
  envPrefix: [],
  plugins: [react()],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  define: {
    'process.env.NODE_ENV': JSON.stringify('production'),
  },
  build: {
    outDir: reportArtifacts.directory,
    emptyOutDir: true,
    cssCodeSplit: false,
    assetsInlineLimit: Number.MAX_SAFE_INTEGER,
    lib: {
      entry: fileURLToPath(new URL('./src/reports/volume-price/main.tsx', import.meta.url)),
      name: 'TrendfolioVolumePriceReport',
      formats: ['iife'],
      fileName: () => reportArtifacts.script,
      cssFileName: reportArtifacts.cssBase,
    },
  },
});
