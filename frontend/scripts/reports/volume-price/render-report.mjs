import { readFile, realpath } from 'node:fs/promises';
import { basename, dirname, join, relative, sep } from 'node:path';
import { fileURLToPath } from 'node:url';

import { writeReport } from '../write-report.mjs';
import { applyEvidence } from './evidence.mjs';
import { publishClose } from './publish-close.mjs';

const sessions = ['intraday', 'midday', 'close'];
const distReportDir = fileURLToPath(new URL('../../../dist-report/', import.meta.url));

function toRelativeHref(fromDir, targetFile) {
  const rel = relative(fromDir, targetFile)
    .split(sep)
    .map((segment) => encodeURIComponent(segment))
    .join('/');
  return rel.startsWith('.') ? rel : `./${rel}`;
}

function escapeHtmlAttr(value) {
  return value
    .replaceAll('&', '&amp;')
    .replaceAll('"', '&quot;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;');
}

async function writeReactOfflineReport(
  data,
  destination,
  publication,
  { distDir = distReportDir, inline = false } = {},
) {
  const cssFile = join(distDir, 'volume-price-report.css');
  const scriptFile = join(distDir, 'volume-price-report.iife.js');

  let styleBlock;
  let scriptBlock;
  try {
    if (inline) {
      const [css, script] = await Promise.all([
        readFile(cssFile, 'utf8'),
        readFile(scriptFile, 'utf8'),
      ]);
      const safeCss = css.replace(/<\/style/gi, '<\\/style');
      const safeScript = script.replace(/<\/script/gi, '<\\/script');
      styleBlock = `    <style>\n${safeCss}\n    </style>`;
      scriptBlock = `    <script>\n${safeScript}\n    </script>`;
    } else {
      const [cssPath, scriptPath] = await Promise.all([realpath(cssFile), realpath(scriptFile)]);
      const destDir = dirname(destination);
      const cssHref = escapeHtmlAttr(toRelativeHref(destDir, cssPath));
      const scriptHref = escapeHtmlAttr(toRelativeHref(destDir, scriptPath));
      styleBlock = `    <link rel="stylesheet" href="${cssHref}" />`;
      scriptBlock = `    <script src="${scriptHref}" onerror="document.getElementById('root').textContent='未加载前端报告产物，请先在项目根目录执行 make build 后刷新，或使用 Chrome / Edge 打开。'"></script>`;
    }
  } catch (error) {
    if (error.code === 'ENOENT') {
      throw new Error(
        '未找到前端离线报告产物 frontend/dist-report/，请先执行 make build 或 pnpm --dir frontend build:report。',
        { cause: error },
      );
    }
    throw error;
  }

  const payload = JSON.stringify(data).replaceAll('<', '\\u003c');
  const title = `${data.symbol} ${data.name} · 量价纯指标报告`
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;');

  const html = `<!doctype html>
<html lang="zh-CN">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
    <title>${title}</title>
${styleBlock}
  </head>
  <body>
    <div id="root"></div>
    <script type="application/json" id="report-data">
${payload}
    </script>
${scriptBlock}
  </body>
</html>
`;

  const publish = publication
    ? (source, output) => publishClose(source, output, publication)
    : undefined;
  await writeReport(destination, html, publish);
}

export async function renderReportFile(inputPath, outputPath, options = {}) {
  const data = JSON.parse(await readFile(inputPath, 'utf8'));
  if (!sessions.includes(data?.session)) {
    throw new Error('session 须为 intraday、midday 或 close。');
  }
  for (const field of ['symbol', 'name', 'tradeDate', 'cutoff']) {
    if (typeof data[field] !== 'string' || !data[field].trim()) {
      throw new Error(`请填写 ${field}。`);
    }
  }

  const filename = basename(outputPath);
  if (!filename || outputPath.endsWith(sep) || filename === '.' || filename === '..') {
    throw new Error('输出路径必须指定报告文件名。');
  }
  // 在 join 折叠 .. 之前由文件系统解析父目录，保留末尾文件名供原子替换。
  const directory = await realpath(dirname(outputPath));
  const destination = join(directory, filename);
  const publication = await applyEvidence(data, directory);
  await writeReactOfflineReport(data, destination, publication, options);
  return data;
}

if (import.meta.main) {
  const args = process.argv.slice(2);
  const inline = args.includes('--inline');
  const positional = args.filter((arg) => arg !== '--inline');
  const [inputPath, outputPath, ...extraArgs] = positional;
  try {
    if (!inputPath || !outputPath || extraArgs.length) {
      throw new Error('用法：node render-report.mjs [--inline] <报告数据 JSON> <输出 HTML>');
    }
    await renderReportFile(inputPath, outputPath, { inline });
  } catch (error) {
    console.error(error.message);
    process.exitCode = 1;
  }
}
