import { expect, test, type Locator } from '@playwright/test';
import type { components } from '@/types/api.generated';
import { seedResearchData } from '../fixtures/research-data';

test.beforeAll(seedResearchData);

const chartChecksum = (canvas: Locator) =>
  canvas.evaluate(async (node) => {
    if (!(node instanceof HTMLCanvasElement)) throw new Error('Missing canvas');
    const digest = await crypto.subtle.digest(
      'SHA-256',
      new TextEncoder().encode(node.toDataURL()),
    );
    return Array.from(new Uint8Array(digest))
      .map((value) => value.toString(16).padStart(2, '0'))
      .join('');
  });

test('均线开关重绘图表且切换标的保持正确口径', async ({ page, request }) => {
  await page.goto('/targets/515880');
  await expect(page.getByRole('img', { name: 'ETF行情数据图表', exact: true })).toHaveCount(1);
  const ma5 = page.getByRole('checkbox', { name: 'MA5', exact: true });
  const ma10 = page.getByRole('checkbox', { name: 'MA10', exact: true });
  const ma20 = page.getByRole('checkbox', { name: 'MA20', exact: true });
  const ma30 = page.getByRole('checkbox', { name: 'MA30', exact: true });
  const ma60 = page.getByRole('checkbox', { name: 'MA60', exact: true });
  await expect(ma5).toBeChecked();
  await expect(ma10).toBeChecked();
  await expect(ma20).toBeChecked();
  await expect(ma30).not.toBeChecked();
  await expect(ma60).not.toBeChecked();
  const canvas = page
    .getByRole('img', { name: 'ETF行情数据图表', exact: true })
    .first()
    .locator('canvas');
  await expect(canvas).toBeVisible();
  const chartCard = page.getByRole('group', { name: '显示参考线', exact: true }).locator('..');
  await chartCard.screenshot({ path: test.info().outputPath('moving-averages-default.png') });
  const checksum = () => chartChecksum(canvas);
  const before = await checksum();
  await page.getByRole('group', { name: '显示参考线' }).getByText('MA30', { exact: true }).click();
  await expect(ma30).toBeChecked();
  await expect.poll(checksum).not.toBe(before);
  await chartCard.screenshot({ path: test.info().outputPath('moving-averages-with-ma30.png') });
  await ma5.focus();
  await page.keyboard.press('Space');
  await expect(ma5).not.toBeChecked();
  // 回到无均线的同一画面，验证显示开关不会重置用户缩放。
  for (const line of [ma10, ma20, ma30]) {
    await line.press('Space');
    await expect(line).not.toBeChecked();
  }
  const breadcrumbs = page.getByRole('navigation', { name: '面包屑' });
  await breadcrumbs.hover();
  const unzoomed = await checksum();
  await canvas.hover({ position: { x: 350, y: 160 } });
  await page.mouse.wheel(0, -500);
  await breadcrumbs.hover();
  await expect.poll(checksum).not.toBe(unzoomed);
  const zoomed = await checksum();
  const sameCanvas = await canvas.elementHandle();
  await ma30.press('Space');
  await expect(ma30).toBeChecked();
  await ma30.press('Space');
  await expect(ma30).not.toBeChecked();
  await expect.poll(checksum).toBe(zoomed);
  expect(await sameCanvas?.evaluate((node) => node.isConnected)).toBe(true);
  await page.getByRole('combobox', { name: '研究标的', exact: true }).click();
  await page.getByRole('option', { name: /^588170/ }).click();
  await expect(page.getByText('synthetic-e2e-only', { exact: false }).first()).toBeVisible();
  const chart = await (await request.get('/api/v1/market/588170/research')).json();
  const context = await (await request.get('/api/v1/workflow/context')).json();
  expect(
    context.trends.find((value: { symbol: string }) => value.symbol === '588170').metrics,
  ).toEqual(chart.trend.metrics);
  expect(chart.trend.metrics.ma5).toBe(chart.bars.at(-1).ma5);
  expect(chart.trend.metrics.ma30).toBe(chart.bars.at(-1).ma30);
  expect(chart.trend.indicator_contract.ma_windows).toEqual([5, 10, 20, 30, 60]);
});

test('自定义短期均线默认显示，中期命中固定周期时保留原开关和默认值', async ({ page, request }) => {
  const path = '/api/v1/market/515880/research';
  const snapshot: components['schemas']['ResearchSnapshot'] = await (
    await request.get(path)
  ).json();
  const { trend, bars } = snapshot;
  trend.strategy_parameters.fast_ma_window = 7;
  trend.strategy_parameters.slow_ma_window = 60;
  trend.metrics.strategy_fast_ma = 1.23456;
  for (const bar of bars) {
    bar.strategy_fast_ma = 1.23456;
    bar.strategy_slow_ma = bar.ma60;
  }
  const previous = bars.at(-2);
  const latest = bars.at(-1);
  if (!previous || !latest) throw new Error('缺少合成日线');
  previous.close = '2.00';
  latest.close = '1.90';
  await page.route('**' + path, (route) => route.fulfill({ json: snapshot }));
  await page.goto('/targets/515880');
  const group = page.getByRole('group', { name: '显示参考线' });
  const custom = group.getByRole('checkbox', { name: 'MA7（规则短期）' });
  await expect(custom).toBeChecked();
  await expect(group.getByRole('checkbox', { name: /^MA60/ })).toHaveCount(1);
  await expect(group.getByRole('checkbox', { name: 'MA60', exact: true })).not.toBeChecked();
  await expect(page.getByText('1.2346', { exact: true })).toBeVisible();
  await expect(
    page.getByRole('region', { name: '当前趋势状态' }).getByText('-5.00%', { exact: true }),
  ).toBeVisible();
  await custom.press('Space');
  await expect(custom).not.toBeChecked();
  await page.getByText('均线与价格口径', { exact: true }).click();
  await expect(page.getByText(/默认显示 MA5\/MA10\/MA20，MA30\/MA60 可按需开启/)).toBeVisible();
});

test('窄屏无整页横向溢出，均线控件可键盘操作', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/targets/515880');
  const ma5 = page.getByRole('checkbox', { name: 'MA5', exact: true });
  await expect(ma5).toBeChecked();
  await ma5.focus();
  await page.keyboard.press('Space');
  await expect(ma5).not.toBeChecked();
  await expect
    .poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    .toBe(true);
});

test('趋势页无需读取持仓账户', async ({ page }) => {
  const accountRequests: string[] = [];
  await page.route('**/api/v1/portfolio', (route) => {
    accountRequests.push(route.request().url());
    return route.abort();
  });
  await page.goto('/targets/515880');
  await expect(page.getByRole('heading', { name: /515880 · 合成通信测试ETF/ })).toBeVisible();
  await expect(page.getByRole('heading', { name: '当前趋势状态', exact: true })).toBeVisible();
  await expect(page.getByRole('img', { name: 'ETF行情数据图表', exact: true })).toHaveCount(1);
  expect(accountRequests).toEqual([]);
});

test('K线提示保持开收低高数值对应并显示日涨跌幅', async ({ page }) => {
  await page.goto('/targets/515880');
  const canvas = page
    .getByRole('img', { name: 'ETF行情数据图表', exact: true })
    .first()
    .locator('canvas');
  await expect(canvas).toBeVisible();
  await canvas.hover({ position: { x: 350, y: 180 } });
  const prices: Record<string, number> = {};
  for (const label of ['开盘价', '收盘价', '最低价', '最高价']) {
    const item = page.getByText(label, { exact: true });
    await expect(item).toBeVisible();
    const line = await item.locator('..').innerText();
    const value = line.match(/\d[\d,]*(?:\.\d+)?/)?.[0];
    expect(value).toBeDefined();
    prices[label] = Number(value?.replaceAll(',', ''));
  }
  // 合成样本的开收相同，高低分别相差 0.02；同时防止翻译错位改变价格含义。
  expect(prices['收盘价']).toBe(prices['开盘价']);
  expect(prices['最低价']).toBeCloseTo((prices['开盘价'] ?? 0) - 0.02, 5);
  expect(prices['最高价']).toBeCloseTo((prices['开盘价'] ?? 0) + 0.02, 5);
  // 合成收盘价逐日增加 0.01，即使当天开收相同，日涨跌幅仍为正。
  const previousClose = (prices['收盘价'] ?? 0) - 0.01;
  const change = page.getByText('涨跌幅', { exact: true }).locator('..');
  await expect(change).toContainText(`+${((0.01 / previousClose) * 100).toFixed(2)}%`);
  for (const label of ['open', 'close', 'lowest', 'highest']) {
    await expect(page.getByText(label, { exact: true })).toHaveCount(0);
  }
});

test('标的详情以键盘切换趋势和行情资料时保持标的且不采集', async ({ page, request }) => {
  const snapshot = await (await request.get('/api/v1/market/588170/research')).json();
  const longSource = 'synthetic-long-source-' + 'source'.repeat(24);
  await page.route('**/api/v1/market/588170/research', (route) =>
    route.fulfill({
      json: {
        ...snapshot,
        trend: {
          ...snapshot.trend,
          market_status: { ...snapshot.trend.market_status, source: longSource },
        },
      },
    }),
  );
  const writes: string[] = [];
  page.on('request', (request) => {
    if (request.method() !== 'GET') writes.push(request.url());
  });
  await page.goto('/targets/588170');
  const evidence = page.getByRole('region', { name: '行情与指标', exact: true });
  const marketChart = evidence.getByRole('img', { name: 'ETF行情数据图表' });
  await expect(marketChart).toHaveCount(1);
  await expect(evidence.getByRole('checkbox', { name: 'MA20', exact: true })).toBeChecked();
  await page.screenshot({ path: test.info().outputPath('research-desktop.png'), fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  await expect
    .poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    .toBe(true);
  await page.screenshot({ path: test.info().outputPath('research-mobile.png'), fullPage: true });
  await evidence.getByRole('tab', { name: '成交量', exact: true }).focus();
  await page.keyboard.press('Enter');
  await expect(marketChart).toHaveCount(1);
  await evidence.getByRole('tab', { name: '关键高低点', exact: true }).click();
  await expect(evidence.getByRole('region', { name: '关键高低点表' })).toBeVisible();
  await expect(evidence).toContainText(longSource);
  const trendTab = page.getByRole('tab', { name: '趋势与预测' });
  const materialsTab = page.getByRole('tab', { name: '行情资料' });
  await trendTab.focus();
  await page.keyboard.press('ArrowRight');
  await expect(materialsTab).toBeFocused();
  await expect(trendTab).toHaveAttribute('aria-selected', 'true');
  await page.keyboard.press('Enter');
  await expect(page).toHaveURL(/\/targets\/588170\?tab=materials$/);
  await expect(page.getByRole('region', { name: '本地行情与来源' })).toBeVisible();
  await expect(page.getByRole('img', { name: 'ETF行情数据图表' })).toHaveCount(0);
  await trendTab.click();
  await expect(page.getByRole('combobox', { name: '研究标的', exact: true })).toContainText(
    '588170',
  );
  expect(writes).toEqual([]);
});

test('区间预设可重复选择，行情换版后手动缩放不重放旧预设', async ({ page, request }) => {
  const path = '/api/v1/market/515880/research';
  const snapshot: components['schemas']['ResearchSnapshot'] = await (
    await request.get(path)
  ).json();
  let revision = 'a'.repeat(64);
  await page.route('**' + path, (route) => route.fulfill({ json: { ...snapshot, revision } }));
  await page.goto('/targets/515880');
  const canvas = page.getByRole('img', { name: 'ETF行情数据图表', exact: true }).locator('canvas');
  const ranges = page.getByRole('group', { name: '图表时间范围' });
  const month = ranges.getByRole('button', { name: '近1月', exact: true });
  const checksum = () => chartChecksum(canvas);
  async function zoom() {
    await canvas.hover({ position: { x: 350, y: 160 } });
    await page.mouse.wheel(0, -500);
    await ranges.hover();
  }
  await expect(canvas).toBeVisible();
  const original = await checksum();
  await zoom();
  await expect.poll(checksum).not.toBe(original);
  const manual = await checksum();
  await month.click();
  await expect(month).toHaveAttribute('aria-pressed', 'true');
  await expect.poll(checksum).not.toBe(manual);
  const preset = await checksum();
  await month.press('Enter');
  await expect.poll(checksum).toBe(preset);
  const levels = page.getByRole('checkbox', { name: '20日高低参考线' });
  await levels.press('Space');
  await expect(levels).not.toBeChecked();
  await levels.press('Space');
  await expect(month).toHaveAttribute('aria-pressed', 'true');
  await zoom();
  await expect(month).toHaveAttribute('aria-pressed', 'false');
  await month.click();
  await expect.poll(checksum).toBe(preset);
  revision = 'b'.repeat(64);
  await page.getByRole('button', { name: '更新行情', exact: true }).click();
  await expect(month).toHaveAttribute('aria-pressed', 'false');
  await expect.poll(checksum).toBe(original);
  await zoom();
  await expect.poll(checksum).toBe(manual);
});

test('不足一个月的日线使用全部已有样本，区间按钮保留键盘选择状态', async ({ page, request }) => {
  const path = '/api/v1/market/515880/research';
  const snapshot: components['schemas']['ResearchSnapshot'] = await (
    await request.get(path)
  ).json();
  const bars = snapshot.bars.slice(-10);
  expect(bars).toHaveLength(10);
  await page.route('**' + path, (route) => route.fulfill({ json: { ...snapshot, bars } }));
  await page.goto('/targets/515880');
  const canvas = page.getByRole('img', { name: 'ETF行情数据图表', exact: true }).locator('canvas');
  const ranges = page.getByRole('group', { name: '图表时间范围' });
  const month = ranges.getByRole('button', { name: '近1月', exact: true });
  const all = ranges.getByRole('button', { name: '全部', exact: true });
  await expect(canvas).toBeVisible();
  await month.press('Enter');
  await expect(month).toHaveAttribute('aria-pressed', 'true');
  const monthChart = await chartChecksum(canvas);
  await all.press('Space');
  await expect(month).toHaveAttribute('aria-pressed', 'false');
  await expect(all).toHaveAttribute('aria-pressed', 'true');
  await expect.poll(() => chartChecksum(canvas)).toBe(monthChart);
});
