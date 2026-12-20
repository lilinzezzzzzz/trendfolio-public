import { execFileSync } from 'node:child_process';
import { cp, readFile, readdir, symlink, writeFile } from 'node:fs/promises';
import { join, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import { expect, test, type TestInfo } from '@playwright/test';

async function buildReportProject(testInfo: TestInfo) {
  // 在测试输出目录构建并调用复制的 CLI，避免读取用户报告或依赖已有 dist-report。
  const root = testInfo.outputPath('frontend');
  const scripts = join(root, 'scripts/reports');
  for (const directory of ['scripts/reports', 'contracts/volume-price']) {
    await cp(directory, join(root, directory), { recursive: true });
  }
  execFileSync('pnpm', ['run', 'build:report', '--outDir', join(root, 'dist-report')], {
    stdio: 'pipe',
  });
  // 独立检查已发布的静态文件名，不从产物定义生成期望值。
  expect(await readdir(join(root, 'dist-report'))).toEqual(
    expect.arrayContaining(['volume-price-report.css', 'volume-price-report.iife.js']),
  );
  const css = await readFile(join(root, 'dist-report/volume-price-report.css'), 'utf8');
  expect(css).toContain('--tf-surface');
  expect(css).not.toMatch(/\.app-shell\b|\.app-sidebar\b|--app-gutter|\.not-found-card\b/);
  expect(css).not.toMatch(
    /\.(?:page-toolbar|form-fields|form-actions|inline-controls|recovery-actions|row-actions|content-tabs|table-link|is-spinning)\b/,
  );
  for (const name of [
    'surface-card',
    'section-heading',
    'cell-nowrap',
    'tone-up',
    'tone-down',
    'tone-flat',
  ])
    expect(css).toContain('.' + name);
  return { root, scripts };
}

test('真实离线报告兼容手填图表，损坏的历史 JSON 显示可读提示', async ({ page }, testInfo) => {
  const { root, scripts } = await buildReportProject(testInfo);
  const input = join(root, 'input.json');
  const data = {
    symbol: '588710',
    name: '合成测试ETF',
    session: 'intraday',
    tradeDate: '2026-11-27',
    cutoff: '10:00',
    chart: {
      series: ['标的'],
      points: [
        { time: '09:31', returns: [null] },
        { time: '10:00', returns: [1] },
      ],
    },
    highlights: ['合成摘要'],
    sources: [],
  };
  await writeFile(input, JSON.stringify(data));
  const errors: Error[] = [];
  page.on('pageerror', (error) => errors.push(error));
  for (const mode of ['linked', 'inline']) {
    const output = join(root, mode + '.html');
    execFileSync(process.execPath, [
      join(scripts, 'volume-price/render-report.mjs'),
      ...(mode === 'inline' ? ['--inline'] : []),
      input,
      output,
    ]);
    const url = pathToFileURL(output).href;
    await page.goto(url);
    await expect(page.getByText('合成摘要')).toBeVisible();
    await expect(page.locator('canvas').first()).toBeVisible();
    const html = await readFile(output, 'utf8');
    const linked = mode === 'linked';
    await expect(page.locator('link[rel="stylesheet"]')).toHaveCount(linked ? 1 : 0);
    await expect(page.locator('script[src]')).toHaveCount(linked ? 1 : 0);
    await expect(page.locator('.content-section').first()).toHaveCSS('display', 'grid');
    await expect(page.locator('.section-heading').first()).toHaveCSS('display', 'flex');
    const archived = {
      ...data,
      evidenceMatched: false,
      chart: {
        ...data.chart,
        priceUnits: [null],
        points: data.chart.points.map((point) => ({ ...point, prices: [1] })),
      },
      recentWindows: null,
      leverage: null,
      metrics: Array.from({ length: 4 }, (_, i) => ({
        label: '旧指标' + (i + 1),
        value: String(i),
      })),
    };
    await writeFile(
      output,
      html.replace(JSON.stringify({ ...data, evidenceMatched: false }), JSON.stringify(archived)),
    );
    await page.reload();
    await expect(page.getByText('合成摘要')).toBeVisible();
    await expect(page.getByText('旧指标4')).toBeVisible();
    await expect(page.locator('canvas').first()).toBeVisible();
    await expect(page.getByText(/超过当前 3 张上限/)).toBeVisible();
    await expect(page.getByText(/空区块已省略/)).toBeVisible();
    const sources = [
      { label: '正常来源', url: 'https://example.invalid/source' },
      { label: '旧链接', url: 'http://example.invalid' },
      { label: '危险链接', url: 'javascript:alert(1)' },
      null,
    ];
    await writeFile(output, html.replace('"sources":[]', '"sources":' + JSON.stringify(sources)));
    await page.reload();
    await expect(page.getByText('合成摘要')).toBeVisible();
    await expect(page.getByText(/已隐藏 3 条/)).toBeVisible();
    await expect(page.getByRole('link', { name: '正常来源' })).toHaveAttribute(
      'href',
      sources[0]!.url,
    );
    await expect(page.locator('a[href^="http:"],a[href^="javascript:"]')).toHaveCount(0);
    await writeFile(
      output,
      html.replace('"series":["标的"]', '"series":["标的"],"priceUnits":["股"]'),
    );
    await page.reload();
    await expect(page.getByText(/report\.chart\.priceUnits\[0\]/)).toBeVisible();
    await expect(page.locator('canvas')).toHaveCount(0);
    await writeFile(output, html.replace('"tradeDate":"2026-11-27"', '"tradeDate":"2026-02-31"'));
    await page.reload();
    await expect(page.getByText(/report\.tradeDate/)).toBeVisible();
    await expect(page.getByText('合成摘要')).toHaveCount(0);
    await writeFile(output, html.replace('"sources":[]', '"sources":{}'));
    await page.reload();
    await expect(page.getByText('报告数据无法读取')).toBeVisible();
    await expect(page.getByText(/report\.sources/)).toBeVisible();
    await writeFile(output, html.replace('"sources":[]', '"sources":'));
    await page.reload();
    await expect(page.getByText('请核对嵌入的 JSON 数据格式。')).toBeVisible();
  }
  expect(errors).toEqual([]);
});

test('午间和日终报告保留不同的指标、资金流、两融和证据链接', async ({ page }, testInfo) => {
  const { root, scripts } = await buildReportProject(testInfo);
  await symlink(resolve('../backend'), testInfo.outputPath('backend'), 'dir');
  const input = join(root, 'input.json');
  const base = { symbol: '588710', name: '合成测试ETF', tradeDate: '2026-11-27' };
  const ready = {
    status: 'ready',
    start_minute: '11:26',
    end_minute: '11:30',
    return_pct: 0.5,
    local_ratio: 1.6,
    local_label: '放量',
    previous_session_ratio: 0.6,
    previous_session_label: '缩量',
    order_flow_main_cny: -20000,
    order_flow: { status: 'ready', main_cny: 50000 },
    tdx_ticks: {
      buy: { amount_cny: 30000 },
      sell: { amount_cny: 20000 },
      buy_ratio_pct: 60,
      price_distribution: { poc_price: 1.23 },
    },
  };
  async function openReport(session: string, payload: object) {
    const output = join(root, session + '.html');
    await writeFile(input, JSON.stringify({ ...base, session, ...payload }));
    execFileSync(process.execPath, [
      join(scripts, 'volume-price/render-report.mjs'),
      input,
      output,
    ]);
    await page.goto(pathToFileURL(output).href);
  }
  await openReport('midday', {
    cutoff: '11:30',
    metrics: [{ label: '合成指标', value: '1.23 元', tone: 'up' }],
    recentWindows: {
      half_session: 'morning',
      available_half_minutes: 120,
      windows: {
        '5m': ready,
        '15m': { status: 'partial', reason: '合成分钟缺口', order_flow_main_cny: 90000 },
      },
    },
  });
  await expect(page.getByText('1.23 元', { exact: true })).toBeVisible();
  await expect(page.getByText('1.23 元', { exact: true })).toHaveCSS('color', 'rgb(212, 56, 56)');
  await expect(page.getByText(/早盘连续半场.*已累计 120 分钟/)).toBeVisible();
  const recent = page.getByRole('region', { name: '连续半场滚动量价指标' });
  await expect(recent).toHaveCSS('overflow-x', 'auto');
  await page.setViewportSize({ width: 390, height: 844 });
  const rowHeader = recent.getByRole('rowheader').first();
  const columnHeader = recent.getByRole('columnheader').first();
  await expect(rowHeader).toHaveCSS('position', 'sticky');
  const left = () => rowHeader.evaluate((cell) => cell.getBoundingClientRect().left);
  const initialLeft = await left();
  expect(
    await recent.evaluate((region) => {
      region.scrollLeft = 150;
      return region.scrollLeft;
    }),
  ).toBeGreaterThan(0);
  await expect.poll(left).toBeCloseTo(initialLeft, 0);
  await expect
    .poll(() => columnHeader.evaluate((cell) => cell.getBoundingClientRect().left))
    .toBeCloseTo(initialLeft, 0);
  for (const value of ['环比前窗', '1.60x', '0.60x', '主力 +5 万', '买占 60%', 'POC 1.230'])
    await expect(recent.getByText(value, { exact: true })).toBeVisible();
  await expect(recent.getByRole('cell', { name: /暂不可用.*合成分钟缺口/ })).toBeVisible();
  await expect(recent.getByText('主力 +9 万')).toHaveCount(0);
  await expect(page.getByRole('region', { name: '融资融券' })).toHaveCount(0);
  await expect(page.getByRole('link', { name: '本次留档证据' })).toHaveCount(0);

  const binding = {
    symbol: base.symbol,
    trade_date: base.tradeDate,
    slot: 'close',
    cutoff: base.tradeDate + 'T15:00:00+08:00',
    context_version: 'synthetic',
  };
  const evidence = {
    binding,
    request_id: 'close-test',
    expected_minutes: ['09:31', '14:57', '15:00'],
    target: { sessions: { [base.tradeDate]: { '15:00': { close: 1.05 } } } },
    session_breakdown: {
      segments: {
        full_day: {
          ...ready,
          start_minute: '09:31',
          end_minute: '14:57',
          order_flow: { status: 'unavailable' },
        },
        afternoon: {
          status: 'ready',
          start_minute: '13:01',
          end_minute: '14:57',
          p0: 1.01,
          p0_type: 'prior_close',
        },
      },
    },
  };
  const extra = {
    ...binding,
    evidence_request_id: evidence.request_id,
    quote_snapshot: {
      status: 'ready',
      parsed: { symbol: base.symbol, quote_time: '20261127150000', prev_close: 1 },
    },
  };
  await writeFile(join(root, 'evidence.json'), JSON.stringify(evidence));
  await writeFile(join(root, 'supplemental-evidence.json'), JSON.stringify(extra));
  await openReport('close', {
    cutoff: '15:00',
    contextVersion: binding.context_version,
    evidenceRequestId: evidence.request_id,
    leverage: { 融资: { judgment: '合成两融' } },
    gaps: ['合成提示'],
  });
  const breakdown = page.getByRole('region', { name: '全天与上下午量价指标' });
  await expect(breakdown.getByText('环比前窗')).toHaveCount(0);
  for (const value of [
    '09:30–14:57',
    '主力 -2 万',
    '较 11:30 收价 1.010',
    '日涨跌 +5.00%（昨收 1.000 → 15:00 收盘 1.050）',
  ])
    await expect(breakdown.getByText(value, { exact: true })).toBeVisible();
  await expect(page.getByText('合成两融')).toBeVisible();
  await expect(page.getByText('合成提示')).toBeVisible();
  for (const [label, file] of [
    ['本次留档证据', 'evidence.json'],
    ['补充附件', 'supplemental-evidence.json'],
  ] as const) {
    const href = await page.getByRole('link', { name: label }).getAttribute('href');
    if (!href) throw new Error('缺少证据链接');
    expect(href).toMatch(/^\.\/evidence\/[a-f0-9]{64}\//);
    expect(href.endsWith('/' + file)).toBe(true);
    expect(await readFile(join(root, href))).toEqual(await readFile(join(root, file)));
  }
});
