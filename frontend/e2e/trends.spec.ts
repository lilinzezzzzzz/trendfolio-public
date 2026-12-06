import { expect, test } from '@playwright/test';
import { seedResearchData } from './fixtures/research-data';

test.beforeAll(seedResearchData);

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
  const checksum = () =>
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

test('本地趋势预测手动生成三个周期，版本或标的变化后清除结果', async ({ page, request }) => {
  const calls: string[] = [];
  const writes: string[] = [];
  page.on('request', (request) => {
    if (/\/market\/\d+\/forecast$/.test(new URL(request.url()).pathname)) calls.push(request.url());
    if (request.method() !== 'GET') writes.push(request.url());
  });
  await page.goto('/targets/515880');
  const panel = page.getByRole('region', { name: '未来趋势预测', exact: true });
  const generate = panel.getByRole('button', { name: '生成趋势预测', exact: true });
  await expect(generate).toBeEnabled();
  await expect(generate).toHaveAccessibleDescription('60 日对数趋势外推 · log-trend-0.1.0');
  expect(calls).toEqual([]);
  const responsePromise = page.waitForResponse((response) =>
    /\/market\/515880\/forecast$/.test(new URL(response.url()).pathname),
  );
  await generate.click();
  const response = await responsePromise;
  expect(response.status()).toBe(200);
  const result = await response.json();
  expect(result.horizons.map((value: { horizon_days: number }) => value.horizon_days)).toEqual([
    5, 10, 20,
  ]);
  await expect(panel.getByRole('status').filter({ hasText: '预测已生成' })).toBeVisible();
  for (const days of [5, 10, 20]) {
    await expect(
      panel.getByRole('article', { name: `未来${days}个交易日预测`, exact: true }),
    ).toBeVisible();
  }
  expect(calls).toHaveLength(1);
  await panel.screenshot({ path: test.info().outputPath('forecast-desktop.png') });
  await page.setViewportSize({ width: 390, height: 844 });
  await expect
    .poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    .toBe(true);
  await panel.screenshot({ path: test.info().outputPath('forecast-mobile.png') });
  const snapshot = await (await request.get('/api/v1/market/515880/research')).json();
  expect(result.source_revision).toBe(snapshot.revision);
  await page.route('**/api/v1/market/515880/research', (route) =>
    route.fulfill({
      json: { ...snapshot, revision: 'f'.repeat(64) },
    }),
  );
  await page.getByRole('button', { name: '刷新本地结果', exact: true }).click();
  await expect(panel.getByRole('button', { name: '生成趋势预测', exact: true })).toBeVisible();
  await expect(panel.getByRole('article')).toHaveCount(0);
  await page.getByRole('combobox', { name: '研究标的', exact: true }).click();
  await page.getByRole('option', { name: /^588170/ }).click();
  await expect(panel.getByRole('button', { name: '生成趋势预测', exact: true })).toBeVisible();
  await expect(panel.getByRole('article')).toHaveCount(0);
  expect(calls).toHaveLength(1);
  expect(writes).toEqual([]);
});

test('本地预测读取失败后可手动重试', async ({ page }) => {
  const url = /\/api\/v1\/market\/\d+\/forecast(?:\?.*)?$/;
  await page.route(url, (route) =>
    route.fulfill({
      status: 503,
      json: { code: 'TEST_FORECAST_FAILURE', message: 'synthetic-forecast-failure' },
    }),
  );
  await page.goto('/targets/515880');
  const panel = page.getByRole('region', { name: '未来趋势预测', exact: true });
  const button = panel.getByRole('button', { name: '生成趋势预测', exact: true });
  await expect(button).toBeEnabled();
  await button.click();
  await expect(
    panel.getByRole('alert').filter({ hasText: 'synthetic-forecast-failure' }),
  ).toBeVisible();
  await expect(button).toBeEnabled();
  await page.unroute(url);
  await button.click();
  await expect(panel.getByRole('article')).toHaveCount(3);
});

test('数据未核实不能生成趋势预测', async ({ page, request }) => {
  const snapshot = await (await request.get('/api/v1/market/515880/research')).json();
  const calls: string[] = [];
  await page.route('**/api/v1/market/515880/research', (route) =>
    route.fulfill({
      json: {
        ...snapshot,
        trend: {
          ...snapshot.trend,
          is_current_verified: false,
          quality_warnings: ['synthetic-forecast-gap'],
          market_status: {
            ...snapshot.trend.market_status,
            status: 'needs_verification',
            warnings: ['synthetic-forecast-gap'],
          },
        },
      },
    }),
  );
  page.on('request', (request) => {
    if (/\/market\/\d+\/forecast$/.test(new URL(request.url()).pathname)) calls.push(request.url());
  });
  await page.goto('/targets/515880');
  const panel = page.getByRole('region', { name: '未来趋势预测', exact: true });
  await expect(panel.getByRole('button', { name: '生成趋势预测', exact: true })).toBeDisabled();
  await panel.getByRole('button', { name: '查看行情资料', exact: true }).click();
  const materials = page.getByRole('tab', { name: '行情资料', selected: true });
  await expect(materials).toBeFocused();
  await expect(page.getByRole('region', { name: '本地行情与来源' })).toBeVisible();
  expect(calls).toEqual([]);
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

test('趋势预测行情读取失败时仍可手动刷新恢复', async ({ page }) => {
  await page.route('**/api/v1/market/*/research', (route) =>
    route.fulfill({
      status: 503,
      json: { code: 'TEST_RESEARCH_READ_FAILURE', message: 'synthetic-research-read-failure' },
    }),
  );
  await page.goto('/targets/515880');
  await expect(
    page.getByRole('alert').filter({ hasText: 'synthetic-research-read-failure' }),
  ).toBeVisible();
  await page.unroute('**/api/v1/market/*/research');
  await page.getByRole('button', { name: '刷新本地结果', exact: true }).click();
  await expect(page.getByRole('heading', { name: '当前趋势状态', exact: true })).toBeVisible();
  await expect(
    page.getByRole('alert').filter({ hasText: 'synthetic-research-read-failure' }),
  ).toHaveCount(0);
  await page.route('**/api/v1/workflow/materials', (route) =>
    route.fulfill({
      status: 503,
      json: { code: 'TEST_DETAIL_FAILURE', message: 'synthetic-detail-material-failure' },
    }),
  );
  await page.goto('/targets/515880?tab=materials');
  await expect(
    page.getByRole('alert').filter({ hasText: 'synthetic-detail-material-failure' }),
  ).toBeVisible();
  await page.unroute('**/api/v1/workflow/materials');
  await page.getByRole('button', { name: '重新读取资料状态' }).click();
  await expect(page.getByRole('region', { name: '本地行情与来源' })).toBeVisible();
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
