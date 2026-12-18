import { expect, test, type Locator } from '@playwright/test';
import { seedResearchData } from '../fixtures/research-data';

test.beforeAll(seedResearchData);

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
  await page.getByText('趋势依据与数据质量', { exact: true }).click();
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

test('预测、资料和证据卡片按内容区宽度换列', async ({ page }) => {
  async function expectColumns(grid: Locator, columns: number) {
    await expect(grid).toBeVisible();
    await expect
      .poll(() =>
        grid.evaluate((element) => {
          const cards = Array.from(element.children, (card) => card.getBoundingClientRect());
          return {
            columns: new Set(cards.map((card) => card.left)).size,
            readable: cards.every((card) => card.width >= 240),
            fits: element.scrollWidth <= element.clientWidth,
          };
        }),
      )
      .toEqual({ columns, readable: true, fits: true });
  }

  await page.goto('/targets/515880');
  const forecast = page.getByRole('region', { name: '未来趋势预测', exact: true });
  await forecast.getByRole('button', { name: '生成趋势预测', exact: true }).click();
  await page.getByText('趋势依据与数据质量', { exact: true }).click();
  const forecastGrid = forecast.locator('.card-grid');
  const evidenceGrid = page.locator('dl.card-grid');
  const viewports = [
    { width: 390, height: 844, forecast: 1, evidence: 1, materials: 1 },
    { width: 900, height: 1000, forecast: 2, evidence: 2, materials: 2 },
    { width: 1440, height: 900, forecast: 3, evidence: 4, materials: 2 },
  ];

  for (const { width, height, forecast, evidence } of viewports) {
    await page.setViewportSize({ width, height });
    await expectColumns(forecastGrid, forecast);
    await expectColumns(evidenceGrid, evidence);
    await forecastGrid.screenshot({ path: test.info().outputPath(`forecast-grid-${width}.png`) });
  }

  await page.setViewportSize({ width: 900, height: 1000 });
  const navigationToggle = page.getByRole('button', { name: '切换导航' });
  await navigationToggle.click();
  await expectColumns(forecastGrid, 3);
  await expectColumns(evidenceGrid, 3);
  await navigationToggle.click();

  await page.getByRole('tab', { name: '行情资料' }).click();
  const materialGrid = page.getByRole('tabpanel', { name: '行情资料' }).locator('.card-grid');
  for (const { width, height, materials } of viewports) {
    await page.setViewportSize({ width, height });
    await expectColumns(materialGrid, materials);
  }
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
  await page.getByRole('button', { name: '重试读取趋势', exact: true }).click();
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
