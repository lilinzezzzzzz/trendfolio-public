import { expect, test } from '@playwright/test';
import { seedResearchData } from '../fixtures/research-data';
import { deferred } from '../fixtures/deferred';

test.beforeAll(seedResearchData);

test('列表逐标的更新，详情更新复用有效行情并保留来源', async ({ page, request }) => {
  const bars = await (await request.get('/api/v1/market/515880/bars')).json();
  const runs = await (await request.get('/api/v1/sync-runs')).json();
  await page.goto('/');
  const row = page.getByRole('row').filter({ hasText: '515880' });
  await expect(row.getByText('可用于分析', { exact: true })).toBeVisible();
  const rowHeight = await row.evaluate((el) => el.getBoundingClientRect().height);
  const prepared = page.waitForResponse((response) =>
    response.url().endsWith('/workflow/materials/prepare'),
  );
  await page.getByRole('button', { name: '更新 515880', exact: true }).click();
  const response = await prepared;
  expect(response.request().postDataJSON()).toEqual({ symbol: '515880' });
  expect(response.status()).toBe(200);
  expect((await response.json()).collection.diagnostics[0].reused).toBe(true);
  const receipt = '515880：已复用本地有效行情';
  const toast = page.getByRole('status').filter({ hasText: receipt });
  await expect(toast).toBeVisible();
  await expect(row).not.toContainText('已复用本地有效行情');
  expect(await row.evaluate((el) => el.getBoundingClientRect().height)).toBe(rowHeight);
  await expect(toast.getByRole('button')).toHaveCount(0);
  await expect(toast).toBeHidden();
  expect(await (await request.get('/api/v1/market/515880/bars')).json()).toEqual(bars);
  expect(await (await request.get('/api/v1/sync-runs')).json()).toEqual(runs);
  await page.getByRole('link', { name: /515880.*合成通信测试ETF/ }).click();
  const trend = page.getByRole('region', { name: '当前趋势状态', exact: true });
  await expect(trend).toBeVisible();
  const snapshotPath = '/api/v1/market/515880/research';
  const snapshot = await (await request.get(snapshotPath)).json();
  const updatedLabel = '合成更新后的趋势状态';
  await page.route(`**${snapshotPath}`, (route) =>
    route.fulfill({
      json: { ...snapshot, trend: { ...snapshot.trend, state_label: updatedLabel } },
    }),
  );
  const refreshed = page.waitForResponse((response) => response.url().endsWith(snapshotPath));
  const update = page.getByRole('button', { name: '更新行情', exact: true });
  await expect(update).toHaveClass(/semi-button-with-icon-only/);
  await expect(update).toHaveText('');
  const updateHint = page.getByRole('tooltip').filter({ hasText: '更新行情' });
  await expect(updateHint).toBeHidden();
  await update.hover();
  await expect(updateHint).toBeVisible();
  await update.click();
  await expect(toast).toBeVisible();
  await expect(page.getByRole('alert').filter({ hasText: receipt })).toHaveCount(0);
  expect((await refreshed).status()).toBe(200);
  await expect(trend.getByText(updatedLabel, { exact: true })).toBeVisible();
});

test('详情页发起更新后切换标的，旧请求完成不误报为当前标的回执', async ({ page, request }) => {
  const inventory = await (await request.get('/api/v1/workflow/materials')).json();
  const reads: string[] = [];
  page.on('request', (req) => {
    const path = new URL(req.url()).pathname;
    if (
      req.method() === 'GET' &&
      [
        '/api/v1/research-targets',
        '/api/v1/workflow/materials',
        '/api/v1/market/515880/research',
        '/api/v1/market/588170/research',
      ].includes(path)
    )
      reads.push(path);
  });
  expect(inventory.materials).toContainEqual(
    expect.objectContaining({ symbol: '515880', analysis_ready: true }),
  );
  const { promise: prepareHeld, release: releasePrepare } = deferred();
  let prepareReceived = 0;
  const { promise: received, release: resolveReceived } = deferred();
  await page.route('**/api/v1/workflow/materials/prepare', async (route) => {
    prepareReceived += 1;
    resolveReceived();
    await prepareHeld;
    await route.fulfill({
      json: {
        inventory,
        collection: {
          errors: [],
          diagnostics: [{ symbol: '515880', reused: true }],
        },
      },
    });
  });

  try {
    await page.goto('/targets/515880');
    await expect(page.getByText(/前复权日线截至 \d{4}-/)).toBeVisible();
    const trend = page.getByRole('region', { name: '当前趋势状态' });
    await expect(trend).toBeVisible();
    await expect(
      page.getByRole('heading', { name: '515880 · 合成通信测试ETF', exact: true }),
    ).toBeVisible();
    const update = page.getByRole('button', { name: '更新行情', exact: true });
    await update.click();
    await received;
    expect(prepareReceived).toBe(1);

    await page.getByRole('combobox', { name: '研究标的', exact: true }).click();
    await page.getByRole('option', { name: /^588170/ }).click();
    await expect(page).toHaveURL(/\/targets\/588170$/);
    await expect(
      page.getByRole('heading', { name: '588170 · 合成半导体测试ETF', exact: true }),
    ).toBeVisible();
    await expect(trend).toBeVisible();
    reads.length = 0;

    const prepared = page.waitForResponse((response) =>
      response.url().endsWith('/workflow/materials/prepare'),
    );
    releasePrepare();
    expect((await prepared).status()).toBe(200);
    await expect(update).toBeEnabled();
    await expect(page.getByText('已复用本地有效行情')).toHaveCount(0);
    expect(reads).toEqual([]);
    const refreshed = page.waitForResponse('**/api/v1/market/515880/research');
    await page.getByRole('combobox', { name: '研究标的', exact: true }).click();
    await page.getByRole('option', { name: /^515880/ }).click();
    expect((await refreshed).status()).toBe(200);
    expect(reads).toEqual(['/api/v1/market/515880/research']);
  } finally {
    releasePrepare();
    await page.unroute('**/api/v1/workflow/materials/prepare');
  }
});

test('列表更新失败按行反馈，详情保留本地行情并支持手动重试', async ({ page, request }) => {
  const inventory = await (await request.get('/api/v1/workflow/materials')).json();
  await page.route('**/api/v1/workflow/materials/prepare', (route) =>
    route.fulfill({
      json: { inventory, collection: { errors: ['synthetic-provider-failure'], diagnostics: [] } },
    }),
  );
  await page.goto('/');
  await page.getByRole('button', { name: '更新 515880', exact: true }).click();
  const first = page.getByRole('row').filter({ hasText: '515880' });
  const second = page.getByRole('row').filter({ hasText: '588170' });
  await expect(first.getByRole('status')).toContainText('synthetic-provider-failure');
  await expect(second.getByRole('status')).toHaveCount(0);
  await page.route('**/api/v1/workflow/materials/prepare', (route) =>
    route.fulfill({
      json: {
        inventory,
        collection: { errors: [], diagnostics: [{ symbol: '515880', reused: false }] },
      },
    }),
  );
  await first.getByRole('button', { name: '更新 515880', exact: true }).click();
  const receipt = '515880：行情已更新并保存在本地';
  await expect(page.getByRole('status').getByText(receipt, { exact: true })).toBeVisible();
  await expect(first.getByRole('status')).toHaveCount(0);
  await expect(first).not.toContainText('行情已更新并保存在本地');
  await page.getByRole('link', { name: /515880.*合成通信测试ETF/ }).click();
  await page.unroute('**/api/v1/workflow/materials/prepare');
  let failedUpdateRequests = 0;
  await page.route('**/api/v1/workflow/materials/prepare', (route) => {
    failedUpdateRequests += 1;
    return route.fulfill({
      status: 503,
      json: { code: 'TEST_UNAVAILABLE', message: 'synthetic-request-failure' },
    });
  });
  const update = page.getByRole('button', { name: '更新行情', exact: true });
  await update.click();
  await expect(
    page.getByRole('alert').filter({ hasText: 'synthetic-request-failure' }),
  ).toBeVisible();
  await expect(page.getByText('synthetic-e2e-only', { exact: false }).first()).toBeVisible();
  await expect(update).toBeEnabled();
  expect(failedUpdateRequests).toBe(1);
  await page.unroute('**/api/v1/workflow/materials/prepare');
  await update.click();
  await expect(page.getByRole('status').filter({ hasText: '已复用本地有效行情' })).toBeVisible();
  await expect(
    page.getByRole('alert').filter({ hasText: 'synthetic-request-failure' }),
  ).toHaveCount(0);
});

test('补取失败只提示对应标的，主行情保持可分析，重试成功清除警告', async ({ page, request }) => {
  const inventory = await (await request.get('/api/v1/workflow/materials')).json();
  let failed = true;
  await page.route('**/api/v1/workflow/materials/prepare', (route) =>
    route.fulfill({
      json: {
        inventory,
        collection: {
          errors: [],
          diagnostics: [
            {
              symbol: '515880',
              reused: true,
              hithink_errors: failed ? { nav: '模拟净值超时' } : {},
            },
          ],
        },
      },
    }),
  );
  await page.goto('/');
  const row = page.getByRole('row').filter({ hasText: '515880' });
  const update = row.getByRole('button', { name: '更新 515880', exact: true });
  await update.click();
  await expect(row.getByRole('status')).toContainText(/已复用.*同花顺.*模拟净值超时/);
  await expect(row.getByText('可用于分析', { exact: true })).toBeVisible();
  await expect(page.getByRole('row').filter({ hasText: '588170' })).not.toContainText(
    '模拟净值超时',
  );
  const receipt = page.getByText('515880：已复用本地有效行情', { exact: true });
  await expect(receipt).toHaveCount(0);
  failed = false;
  await update.click();
  await expect(receipt).toBeVisible();
  await expect(row.getByRole('status')).toHaveCount(0);
  failed = true;
  await page.getByRole('link', { name: /515880.*合成通信测试ETF/ }).click();
  await page.getByRole('button', { name: '更新行情', exact: true }).press('Enter');
  await expect(page.getByText(/已复用.*同花顺.*模拟净值超时/)).toBeVisible();
});
