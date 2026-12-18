import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import react from '@vitejs/plugin-react';
import { parse } from 'smol-toml';

const viteDevConfig = new URL('../../configs/vite.toml', import.meta.url);
const devKeys = new Set(['host', 'port', 'proxy_target', 'strict_port', 'change_origin']);

export function readViteDevSettings(file = viteDevConfig) {
  const config = parse(readFileSync(file, 'utf8'), { integersAsBigInt: true });
  const unknown = Object.keys(config).filter((key) => !devKeys.has(key));
  if (unknown.length > 0) {
    throw new Error(`Vite config ${file}: unknown fields ${unknown.join(', ')}`);
  }

  const {
    host,
    port,
    proxy_target: target,
    strict_port: strictPort,
    change_origin: changeOrigin,
  } = config;
  if (typeof host !== 'string' || host.length === 0 || /\s/u.test(host)) {
    throw new Error(`Vite config ${file}: host must be a non-empty string without whitespace`);
  }
  if (typeof port !== 'bigint' || port < 1n || port > 65535n) {
    throw new Error(`Vite config ${file}: port must be an integer from 1 to 65535`);
  }
  const authority = typeof target === 'string' ? /^https?:\/\/([^/?#\\\s]+)/i.exec(target) : null;
  const proxyURL = typeof target === 'string' ? URL.parse(target) : null;
  if (
    typeof target !== 'string' ||
    !authority ||
    authority[1].includes('@') ||
    /[\s\\]/u.test(target) ||
    !proxyURL
  ) {
    throw new Error(`Vite config ${file}: proxy_target must be an HTTP(S) URL without credentials`);
  }
  if (proxyURL.port === '0') {
    throw new Error(`Vite config ${file}: proxy_target must not use port 0`);
  }
  if (strictPort !== true) {
    throw new Error(`Vite config ${file}: strict_port must be true`);
  }
  if (typeof changeOrigin !== 'boolean') {
    throw new Error(`Vite config ${file}: change_origin must be a boolean`);
  }

  return { host, port: Number(port), strictPort, proxy: { '/api': { target, changeOrigin } } };
}

export function createViteSettings(settings, devServer) {
  return {
    envDir: false,
    envPrefix: [],
    plugins: [react()],
    resolve: { alias: { '@': fileURLToPath(new URL('../../src', import.meta.url)) } },
    define: {
      __APPLICATION_INFO__: JSON.stringify({
        title: settings.application.title,
        version: settings.application.version,
      }),
    },
    build: {
      outDir: settings.frontend_dir,
      emptyOutDir: settings.frontend_clean_output,
    },
    server: devServer && { ...devServer, allowedHosts: settings.allowed_hosts },
  };
}
