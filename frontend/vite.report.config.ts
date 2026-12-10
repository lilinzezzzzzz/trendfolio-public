import { fileURLToPath } from 'node:url';
import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';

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
    outDir: 'dist-report',
    emptyOutDir: true,
    cssCodeSplit: false,
    assetsInlineLimit: Number.MAX_SAFE_INTEGER,
    lib: {
      entry: fileURLToPath(new URL('./src/features/volume-price-report/main.tsx', import.meta.url)),
      name: 'TrendfolioVolumePriceReport',
      formats: ['iife'],
      fileName: () => 'volume-price-report.iife.js',
      cssFileName: 'volume-price-report',
    },
  },
});
