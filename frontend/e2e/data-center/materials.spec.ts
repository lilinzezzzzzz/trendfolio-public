import { expect, test } from '@playwright/test';
import { seedResearchData } from '../fixtures/research-data';

test.beforeAll(seedResearchData);

test('标的中心列表与详情窄屏可用，只读取本地数据并保留来源口径', async ({ page }) => {
  const forbidden: string[] = [];
  const writes: string[] = [];
  page.on('request', (request) => {
    if (
      /\/workflow\/(context|reports|notes)|\/api\/v1\/reports|\/automation\/|\/api\/v1\/(portfolio|ledger)/.test(
        request.url(),
      )
    )
      forbidden.push(request.url());
    if (request.method() !== 'GET') writes.push(request.url());
  });
  await page.goto('/');
  const list = page.getByRole('region', { name: 'ETF 观察列表', exact: true });
  await expect(list.getByRole('link', { name: /515880/ })).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  await expect
    .poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    .toBe(true);
  await expect(list.getByRole('columnheader', { name: '研究标的' })).toBeVisible();
  expect(await list.evaluate((node) => node.scrollWidth > node.clientWidth)).toBe(true);
  const update = list.getByRole('button', { name: '更新 515880', exact: true });
  await update.scrollIntoViewIfNeeded();
  await expect(update).toBeInViewport();
  await expect(list.getByRole('button', { name: '移出 515880', exact: true })).toBeInViewport();
  await list.evaluate((node) => (node.scrollLeft = 0));
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.screenshot({ path: test.info().outputPath('data-list-mobile.png'), fullPage: true });
  await page.getByRole('button', { name: '添加 ETF', exact: true }).click();
  const dialog = page.getByRole('dialog', { name: '添加 ETF', exact: true });
  await expect(dialog.getByLabel('ETF代码', { exact: true })).toBeFocused();
  await page.keyboard.press('Tab');
  await expect(dialog.getByLabel('标的名称', { exact: true })).toBeFocused();
  await page.keyboard.press('Tab');
  await expect(dialog.getByRole('button', { name: /^取\s*消$/ })).toBeFocused();
  await page.keyboard.press('Tab');
  await expect(dialog.getByRole('button', { name: '确认添加', exact: true })).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(dialog).not.toBeVisible();
  await list.getByRole('link', { name: /515880/ }).click();
  await page.getByRole('tab', { name: '行情资料' }).click();
  const local = page.getByRole('region', { name: '本地行情与来源', exact: true });
  await expect(local.getByText('synthetic-e2e-only', { exact: false }).first()).toBeVisible();
  await expect(local.getByRole('rowheader', { name: '未复权', exact: true })).toBeVisible();
  await expect(local.getByRole('rowheader', { name: '前复权', exact: true })).toBeVisible();
  await expect
    .poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    .toBe(true);
  await local.focus();
  await expect(local).toBeFocused();
  await page.keyboard.press('ArrowRight');
  await expect.poll(() => local.evaluate((node) => node.scrollLeft)).toBeGreaterThan(0);
  await local.evaluate((node) => {
    node.scrollLeft = 0;
  });
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.screenshot({ path: test.info().outputPath('data-detail-mobile.png'), fullPage: true });
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.screenshot({
    path: test.info().outputPath('data-detail-desktop.png'),
    fullPage: true,
  });
  await expect(
    page.getByRole('button', { name: /导出|导入|快照|检查本地资料|只补齐缺口/ }),
  ).toHaveCount(0);
  expect(forbidden).toEqual([]);
  expect(writes).toEqual([]);
});

test('详情按地址隔离采集记录，直接访问和刷新保持当前标的', async ({ page }) => {
  const writes: string[] = [];
  page.on('request', (request) => {
    if (request.method() !== 'GET') writes.push(request.url());
  });
  await page.route(/\/api\/v1\/sync-runs(?:\?.*)?$/, (route) => {
    const symbol = new URL(route.request().url()).searchParams.get('symbol');
    return route.fulfill({
      json:
        symbol === '515880'
          ? [
              {
                id: '00000000-0000-7000-8000-000000000701',
                symbol,
                status: 'success',
                detail: 'synthetic-selected-record',
                created_at: '2026-11-12T16:00:00+08:00',
              },
            ]
          : [],
    });
  });
  await page.goto('/data/515880');
  await expect(page).toHaveURL(/\/targets\/515880\?tab=materials$/);
  const runs = page.getByRole('region', { name: '最近采集记录', exact: true });
  await expect(runs.getByText('synthetic-selected-record', { exact: true })).toBeVisible();
  await page
    .getByRole('navigation', { name: '面包屑', exact: true })
    .getByRole('link', { name: '标的中心', exact: true })
    .click();
  await page.getByRole('link', { name: /588170.*合成半导体测试ETF/ }).click();
  await expect(
    page.getByRole('heading', { name: '588170 · 合成半导体测试ETF', exact: true }),
  ).toBeVisible();
  await page.getByRole('tab', { name: '行情资料' }).click();
  await expect(runs.getByText('该 ETF 暂无采集记录', { exact: true })).toBeVisible();
  await expect(runs.getByText('synthetic-selected-record', { exact: true })).toHaveCount(0);
  await page.reload();
  await expect(page).toHaveURL(/\/targets\/588170\?tab=materials$/);
  await expect(
    page.getByRole('heading', { name: '588170 · 合成半导体测试ETF', exact: true }),
  ).toBeVisible();
  await page.getByRole('tab', { name: '趋势与预测' }).click();
  await expect(page.getByRole('combobox', { name: '研究标的', exact: true })).toContainText(
    '588170',
  );
  expect(writes).toEqual([]);
});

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
  let releasePrepare: (() => void) | undefined;
  const prepareHeld = new Promise<void>((resolve) => {
    releasePrepare = resolve;
  });
  let prepareReceived = 0;
  let resolveReceived!: () => void;
  const received = new Promise<void>((resolve) => {
    resolveReceived = resolve;
  });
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
    releasePrepare?.();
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
    releasePrepare?.();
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

test('观察列表增删后，重新打开已有标的会回读包含新范围的趋势版本', async ({ page, request }) => {
  const extra = '650409';
  const path = '**/api/v1/market/515880/research';
  const home = page
    .getByRole('navigation', { name: '面包屑' })
    .getByRole('link', { name: '标的中心' });
  async function openSnapshot() {
    const response = page.waitForResponse(path);
    await page.getByRole('link', { name: /515880.*合成通信测试ETF/ }).click();
    const snapshot = await (await response).json();
    await expect(page.getByRole('region', { name: '当前趋势状态' })).toBeVisible();
    expect(snapshot.revision).toMatch(/^[a-f0-9]{64}$/);
    return snapshot.revision;
  }
  await page.goto('/');
  const before = await openSnapshot();
  await home.click();
  try {
    await page.getByRole('button', { name: '添加 ETF', exact: true }).click();
    const add = page.getByRole('dialog', { name: '添加 ETF' });
    await add.getByLabel('ETF代码').fill(extra);
    await add.getByLabel('标的名称').fill('合成范围测试');
    await add.getByRole('button', { name: '确认添加' }).click();
    await expect(add).toBeHidden();
    const added = await openSnapshot();
    expect(added).not.toBe(before);
    await home.click();
    await page.getByRole('button', { name: '移出 ' + extra }).click();
    const remove = page.getByRole('dialog', { name: '移出观察列表' });
    await remove.getByRole('button', { name: '确认移出' }).click();
    await expect(remove).toBeHidden();
    expect(await openSnapshot()).not.toBe(added);
  } finally {
    await request.delete('/api/v1/research-targets/' + extra);
  }
});

test('其他入口增删观察标的后更新当前行情，重新进入另一标的时使用最新范围版本', async ({
  page,
  request,
}) => {
  const extra = '650408';
  const path = '**/api/v1/market/588170/research';
  const initial = page.waitForResponse(path);
  await page.goto('/targets/588170');
  const before = await (await initial).json();
  const picker = page.getByRole('combobox', { name: '研究标的', exact: true });
  await picker.click();
  await page.getByRole('option', { name: /^515880/ }).click();
  await expect(page.getByText(/前复权日线截至 \d{4}-/)).toBeVisible();
  await expect(page.getByRole('region', { name: '当前趋势状态' })).toBeVisible();
  const created = await request.post('/api/v1/research-targets', {
    data: { symbol: extra, name: '合成临时标的' },
  });
  expect(created.ok()).toBe(true);
  expect((await request.delete('/api/v1/research-targets/' + extra)).ok()).toBe(true);
  const prepared = page.waitForResponse('**/api/v1/workflow/materials/prepare');
  const update = page.getByRole('button', { name: '更新行情', exact: true });
  await update.click();
  expect((await prepared).ok()).toBe(true);
  await expect(update).toBeEnabled();
  const refreshed = page.waitForResponse(path);
  await picker.click();
  await page.getByRole('option', { name: /^588170/ }).click();
  const after = await (await refreshed).json();
  expect(after.revision).toMatch(/^[a-f0-9]{64}$/);
  expect(after.revision).not.toBe(before.revision);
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
