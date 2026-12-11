import { access, link, mkdtemp, readFile, rename, rm, writeFile } from 'node:fs/promises';
import { dirname, join, relative, resolve, sep } from 'node:path';
import { fileURLToPath } from 'node:url';

const sessions = ['intraday', 'midday', 'close'];
// 盘后复盘报告允许在原归档目录重新生成并覆盖；盘中与午间报告保持只写一次。
const overwritableSessions = new Set(['close']);
const hasPrice = (price) => Number.isFinite(price) && price > 0;
const hasCode = (label, code) =>
  code && typeof label === 'string' && label.match(/\b\d{6}\b/g)?.includes(code);

const distReportDir = fileURLToPath(new URL('../../../../frontend/dist-report/', import.meta.url));

function alignedChart(data, evidence) {
  const times = evidence.expected_minutes;
  const aligned = evidence.aligned;
  const comparison = evidence.comparison;
  const opening = evidence.target?.sessions?.[data.tradeDate]?.[times?.[0]]?.open;
  const comparisonOpening = comparison?.prices?.[times?.[0]]?.open;
  if (
    times?.[0] !== '09:31' ||
    times.at(-1) !== data.cutoff ||
    times.length !== aligned?.length ||
    !aligned.every(
      (row, i) =>
        row.minute_end === times[i] &&
        [row.etf, row.comparison, row.etf_return_pct, row.comparison_return_pct].every(
          Number.isFinite,
        ),
    ) ||
    !comparison?.secid ||
    ![opening, comparisonOpening].every(hasPrice)
  )
    return;

  const isIndex = comparison.kind === 'index';
  const unit = isIndex ? '点' : '元';
  return {
    series: [
      data.symbol + ' ' + data.name,
      (isIndex ? '跟踪指数 ' : '同指数 ETF ') + comparison.secid.split('.').pop(),
    ],
    priceUnits: ['元', unit],
    description: `涨跌幅按各自首个完整分钟的开盘价计算，标的为 ${opening} 元，对照为 ${comparisonOpening} ${unit}。`,
    caption: `北京时间 09:31–${data.cutoff}，各点为完整分钟收价。`,
    points: aligned.map((row, index) => ({
      minute: index + 1,
      time: row.minute_end,
      prices: [row.etf, row.comparison],
      returns: [row.etf_return_pct, row.comparison_return_pct],
    })),
  };
}

function hasQuotedChart(chart, times, codes, units) {
  return (
    times.length >= 2 &&
    chart?.series?.length === codes.length &&
    codes.every((code, index) => hasCode(chart.series[index], code)) &&
    units.every((unit, index) => chart.priceUnits?.[index] === unit) &&
    chart.points?.length === times.length &&
    chart.points.every(
      (point, index) =>
        point.time === times[index] &&
        Number.isFinite(point.minute) &&
        (index === 0 || point.minute > chart.points[index - 1].minute) &&
        point.prices?.length === codes.length &&
        point.prices.every(hasPrice) &&
        point.returns?.length === codes.length &&
        point.returns.every(Number.isFinite),
    )
  );
}

function useTargetOnly(data, evidence, indexCode) {
  const times = evidence.expected_minutes;
  const indexLabel = indexCode ? `跟踪指数 ${indexCode}` : '跟踪指数';
  const gap = [
    `${indexLabel} 缺少完整同窗分钟行情。`,
    ...(evidence.data_gate?.comparison_gaps ?? []),
  ].join(' ');
  data.gaps = [...(data.gaps ?? []), gap];
  if (hasQuotedChart(data.chart, times, [data.symbol], ['元'])) {
    data.chart.description = [gap, data.chart.description].filter(Boolean).join(' ');
    return;
  }

  const bars = evidence.target?.sessions?.[data.tradeDate] ?? {};
  const first = times.find((minute) => hasPrice(bars[minute]?.open) && hasPrice(bars[minute]?.close));
  const opening = bars[first]?.open;
  data.chart = {
    series: [data.symbol + ' ' + data.name],
    priceUnits: ['元'],
    description: first
      ? `${gap} 图中涨跌幅按 ${first} 分钟开盘价 ${opening} 元计算。`
      : `${gap} 标的分钟行情不足，走势待核实。`,
    caption: `北京时间 ${times[0]}–${data.cutoff}，各点为完整分钟收价，缺口断线显示。`,
    points: first
      ? times.map((time, index) => {
          const close = bars[time]?.close;
          return {
            minute: index + 1,
            time,
            prices: [hasPrice(close) ? close : null],
            returns: [hasPrice(close) ? (close / opening - 1) * 100 : null],
          };
        })
      : [],
  };
}

async function loadMatchingEvidence(data, directory) {
  if (!data.contextVersion) return null;
  let evidence;
  try {
    evidence = JSON.parse(await readFile(join(directory, 'evidence.json'), 'utf8'));
  } catch (error) {
    if (error.code === 'ENOENT') return null;
    throw error;
  }
  const binding = evidence.binding;
  if (
    binding?.symbol !== data.symbol ||
    binding?.trade_date !== data.tradeDate ||
    binding?.context_version !== data.contextVersion
  )
    return null;
  return evidence;
}

function prepareChart(data, evidence) {
  if (!evidence) return;
  const binding = evidence.binding;

  const chart = data.chart;
  const policy = evidence.comparison_policy;
  if (
    policy?.allow_peer_fallback === false &&
    binding.slot === data.session &&
    binding.cutoff?.slice(11, 16) === data.cutoff &&
    evidence.expected_minutes?.at(-1) === data.cutoff
  ) {
    const times = evidence.expected_minutes;
    const indexCode = policy.index_secid?.split('.').pop();
    const comparison = evidence.comparison;
    const fromEvidence =
      comparison?.kind === 'index' && comparison.secid === policy.index_secid
        ? alignedChart(data, evidence)
        : undefined;
    const chartTimes = new Set(
      Array.isArray(chart?.points) ? chart.points.map((point) => point.time) : [],
    );
    const expectedChartTimes = fromEvidence ? times.filter((time) => chartTimes.has(time)) : times;
    if (hasQuotedChart(chart, expectedChartTimes, [data.symbol, indexCode], ['元', '点'])) return;
    if (fromEvidence) data.chart = fromEvidence;
    else useTargetOnly(data, evidence, indexCode);
    return;
  }

  if (chart === undefined) {
    if (binding.slot === data.session && binding.cutoff?.slice(11, 16) === data.cutoff) {
      data.chart = alignedChart(data, evidence);
    }
    return;
  }

  if (!chart?.points?.length || !chart.series?.length) return;
  if (chart.priceUnits?.length && chart.points.every((point) => Array.isArray(point.prices)))
    return;

  const quotes = [
    { code: data.symbol, unit: '元', bars: evidence.target?.sessions?.[data.tradeDate] },
    {
      code: evidence.comparison?.secid?.split('.').pop(),
      unit: evidence.comparison?.kind === 'index' ? '点' : '元',
      bars: evidence.comparison?.prices,
    },
  ];
  const sources = chart.series.map((label) => quotes.find((quote) => hasCode(label, quote.code)));
  chart.priceUnits = sources.map(
    (source, index) => chart.priceUnits?.[index] ?? source?.unit ?? null,
  );
  for (const point of chart.points) {
    point.prices ??= sources.map((source) => source?.bars?.[point.time]?.close ?? null);
  }
}

async function loadMatchingSupplemental(evidence, directory) {
  try {
    const supplemental = JSON.parse(
      await readFile(join(directory, 'supplemental-evidence.json'), 'utf8'),
    );
    if (supplemental?.evidence_request_id === evidence.request_id) return supplemental;
  } catch (error) {
    if (error.code !== 'ENOENT') throw error;
  }
  return null;
}

function prepareRecentWindows(data, evidence, supplemental) {
  if (!['intraday', 'midday'].includes(data.session) || data.recentWindows !== undefined) return;
  if (!evidence?.recent_windows || typeof evidence.recent_windows !== 'object') return;
  const binding = evidence.binding;
  if (binding?.slot !== data.session || binding?.cutoff?.slice(11, 16) !== data.cutoff) return;

  const recent = structuredClone(evidence.recent_windows);
  if (supplemental?.recent_windows && typeof supplemental.recent_windows === 'object') {
    for (const [key, supWin] of Object.entries(supplemental.recent_windows)) {
      const targetWin = recent.windows?.[key];
      if (!targetWin || targetWin.status !== 'ready' || !supWin || typeof supWin !== 'object')
        continue;
      if (supWin.order_flow) targetWin.order_flow = supWin.order_flow;
      if (supWin.tdx_ticks) targetWin.tdx_ticks = supWin.tdx_ticks;
    }
  }
  data.recentWindows = recent;
}

function prepareSessionBreakdown(data, evidence, supplemental) {
  if (data.session !== 'close' || data.sessionBreakdown !== undefined) return;
  if (!evidence?.session_breakdown || typeof evidence.session_breakdown !== 'object') return;
  if (evidence.binding?.slot !== 'close') return;

  const breakdown = structuredClone(evidence.session_breakdown);
  if (supplemental?.session_breakdown && typeof supplemental.session_breakdown === 'object') {
    for (const [key, supSeg] of Object.entries(supplemental.session_breakdown)) {
      const targetSeg = breakdown.segments?.[key];
      if (!targetSeg || targetSeg.status !== 'ready' || !supSeg || typeof supSeg !== 'object')
        continue;
      if (supSeg.order_flow) targetSeg.order_flow = supSeg.order_flow;
      if (supSeg.tdx_ticks) targetSeg.tdx_ticks = supSeg.tdx_ticks;
    }
  }
  breakdown.daily_close ??= buildDailyClose(data, evidence, supplemental);
  data.sessionBreakdown = breakdown;
}

// 日涨跌以交易所昨收参考价为基准、15:00 收盘集合竞价价为终点，与连续竞价分段涨跌分开列示。
// 昨收只采用与交易日同日的报价快照；历史重采时快照日期不符，昨收与日涨跌留空待核实。
function buildDailyClose(data, evidence, supplemental) {
  const closeBar = evidence.target?.sessions?.[data.tradeDate]?.['15:00'];
  const close = hasPrice(closeBar?.close) ? closeBar.close : null;
  const quote =
    supplemental?.quote_snapshot?.status === 'ready' ? supplemental.quote_snapshot.parsed : null;
  const quoteOnTradeDate =
    typeof quote?.quote_time === 'string' &&
    quote.quote_time.slice(0, 8) === data.tradeDate.replaceAll('-', '');
  const previousClose = quoteOnTradeDate && hasPrice(quote.prev_close) ? quote.prev_close : null;
  return {
    close,
    close_minute: close === null ? null : '15:00',
    previous_close: previousClose,
    previous_close_source: previousClose === null ? null : 'quote_snapshot.prev_close',
    return_pct: close !== null && previousClose !== null ? (close / previousClose - 1) * 100 : null,
  };
}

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
  { distDir = distReportDir, inline = false } = {},
) {
  const cssFile = join(resolve(distDir), 'volume-price-report.css');
  const scriptFile = join(resolve(distDir), 'volume-price-report.iife.js');

  let css;
  let script;
  try {
    if (inline) {
      [css, script] = await Promise.all([readFile(cssFile, 'utf8'), readFile(scriptFile, 'utf8')]);
    } else {
      await Promise.all([access(cssFile), access(scriptFile)]);
    }
  } catch (error) {
    if (error.code === 'ENOENT') {
      throw new Error(
        '未找到前端离线报告产物 frontend/dist-report/，请先执行 make build 或 pnpm --dir frontend build:report。',
      );
    }
    throw error;
  }

  const payload = JSON.stringify(data).replaceAll('<', '\\u003c');
  const title = `${data.symbol} ${data.name} · 量价纯指标报告`
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;');

  let styleBlock;
  let scriptBlock;
  if (inline) {
    const safeCss = css.replace(/<\/style/gi, '<\\/style');
    const safeScript = script.replace(/<\/script/gi, '<\\/script');
    styleBlock = `    <style>\n${safeCss}\n    </style>`;
    scriptBlock = `    <script>\n${safeScript}\n    </script>`;
  } else {
    const destDir = dirname(resolve(destination));
    const cssHref = escapeHtmlAttr(toRelativeHref(destDir, cssFile));
    const scriptHref = escapeHtmlAttr(toRelativeHref(destDir, scriptFile));
    styleBlock = `    <link rel="stylesheet" href="${cssHref}" />`;
    scriptBlock = `    <script src="${scriptHref}" onerror="document.getElementById('root').textContent='未加载前端报告产物，请先在项目根目录执行 make build 后刷新，或使用 Chrome / Edge 打开。'"></script>`;
  }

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

  const temporaryDirectory = await mkdtemp(join(dirname(destination), '.report-'));
  try {
    const temporaryReport = join(temporaryDirectory, 'report.html');
    await writeFile(temporaryReport, html, 'utf8');
    if (overwritableSessions.has(data.session)) {
      await rename(temporaryReport, destination);
    } else {
      await link(temporaryReport, destination);
    }
  } finally {
    await rm(temporaryDirectory, { recursive: true });
  }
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

  const outputDir = dirname(outputPath);
  const evidence = await loadMatchingEvidence(data, outputDir);
  const supplemental = evidence ? await loadMatchingSupplemental(evidence, outputDir) : null;
  prepareChart(data, evidence);
  prepareRecentWindows(data, evidence, supplemental);
  prepareSessionBreakdown(data, evidence, supplemental);
  await writeReactOfflineReport(data, outputPath, options);
  return data;
}

const isDirectExecution =
  typeof process.argv[1] === 'string' &&
  resolve(process.argv[1]) === fileURLToPath(import.meta.url);

if (isDirectExecution) {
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
