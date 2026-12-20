// Vite 的 cssFileName 接收不带扩展名的名称，离线 HTML 引用完整文件名。
const base = 'volume-price-report';

export const reportArtifacts = {
  directory: 'dist-report',
  cssBase: base,
  stylesheet: `${base}.css`,
  script: `${base}.iife.js`,
} as const;
