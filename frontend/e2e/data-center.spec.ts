import { expect, test } from '@playwright/test';
import { seedResearchData } from './fixtures/research-data';

test.beforeAll(seedResearchData);

test('宽屏和窄屏的列表页头将搜索和添加 ETF 放在面包屑下方的同一行', async ({ page }) => {
  await page.goto('/');
  const header = page.getByRole('main').locator('header.page-toolbar');
  const breadcrumbs = header.getByRole('navigation', { name: '面包屑' });
  const search = header.getByRole('search');
  const input = search.getByRole('searchbox', { name: '搜索研究标的' });
  const add = header.getByRole('button', { name: '添加 ETF', exact: true });
  const table = page.getByRole('region', { name: 'ETF 观察列表' });
  await expect(add).toBeEnabled();
  await expect(table).toBeVisible();
  await expect(page.getByText('日历可用', { exact: true })).toHaveCount(0);
  await expect(page.getByText(/最近应完成交易日/)).toHaveCount(0);

  for (const width of [1280, 320]) {
    await page.setViewportSize({ width, height: 800 });
    // 视口切换后，控件可能要到后续布局帧才完成对齐。
    await expect
      .poll(
        async () => {
          const [crumbBox, searchBox, addBox, tableBox] = await Promise.all([
            breadcrumbs.boundingBox(),
            search.boundingBox(),
            add.boundingBox(),
            table.boundingBox(),
          ]);
          if (!crumbBox || !searchBox || !addBox || !tableBox) return null;
          return {
            belowBreadcrumbs: searchBox.y >= crumbBox.y + crumbBox.height,
            sameRow:
              Math.abs(searchBox.y + searchBox.height / 2 - (addBox.y + addBox.height / 2)) <= 1,
            aboveTable: searchBox.y + searchBox.height <= tableBox.y,
            alignedWithTable: Math.abs(searchBox.x - tableBox.x) <= 1,
            buttonAfterSearch: addBox.x >= searchBox.x + searchBox.width,
            buttonAlignedRight:
              Math.abs(addBox.x + addBox.width - tableBox.x - tableBox.width) <= 1,
            withinViewport: addBox.x + addBox.width <= width,
          };
        },
        { message: `${width}px 下搜索框和添加按钮应在第二行分别对齐列表两侧` },
      )
      .toEqual({
        belowBreadcrumbs: true,
        sameRow: true,
        aboveTable: true,
        alignedWithTable: true,
        buttonAfterSearch: true,
        buttonAlignedRight: true,
        withinViewport: true,
      });
  }

  await input.focus();
  await page.keyboard.press('Tab');
  await expect(add).toBeFocused();
  await page.keyboard.press('Tab');
  await expect(table).toBeFocused();
});

test('新增 ETF 只悬停时可按 Esc 关闭提示并保留搜索框焦点', async ({ page }) => {
  await page.goto('/');
  const search = page.getByRole('searchbox', { name: '搜索研究标的' });
  const add = page.getByRole('button', { name: '添加 ETF', exact: true });
  const hint = page.getByRole('tooltip').filter({ hasText: '添加 ETF' });
  await search.focus();
  await add.hover();
  await expect(hint).toHaveCSS('opacity', '1');
  await expect(add).toHaveAccessibleDescription('');
  await page.keyboard.press('Escape');
  await expect(hint).toBeHidden();
  await expect(search).toBeFocused();
  await page.mouse.move(0, 0);
  await add.hover();
  await expect(hint).toHaveCSS('opacity', '1');
});

test('标的中心列表添加和移出标的，详情可直达且不改变账户与历史', async ({ page, request }) => {
  const accountBefore = await (await request.get('/api/v1/portfolio')).json();
  const ledgerBefore = await (await request.get('/api/v1/ledger')).json();
  const writes: string[] = [];
  page.on('request', (request) => {
    if (request.url().endsWith('/workflow/materials/prepare')) writes.push(request.url());
  });
  await page.goto('/');
  await expect(page.locator('form')).toHaveCount(0);
  const opener = page.getByRole('button', { name: '添加 ETF', exact: true });
  await expect(opener).toHaveText('');
  await opener.hover();
  const hint = page.getByRole('tooltip').filter({ hasText: '添加 ETF' });
  await expect(hint).toBeVisible();
  await opener.press('Enter');
  const dialog = page.getByRole('dialog', { name: '添加 ETF', exact: true });
  await expect(dialog.getByLabel('ETF代码', { exact: true })).toBeFocused();
  await expect(hint).toBeHidden();
  const cancel = dialog.getByRole('button', { name: '取消', exact: true });
  await expect(cancel).toHaveCSS('border-top-color', 'rgba(0, 0, 0, 0)');
  await dialog.getByRole('button', { name: '确认添加', exact: true }).click();
  await expect(dialog.getByLabel('ETF代码', { exact: true })).toBeFocused();
  expect(
    await dialog
      .getByLabel('ETF代码')
      .evaluate((node: HTMLInputElement) => node.validity.valueMissing),
  ).toBe(true);
  await dialog.getByLabel('ETF代码', { exact: true }).fill('123456');
  await page.keyboard.press('Escape');
  await expect(dialog).not.toBeVisible();
  await expect(opener).toBeFocused();
  await opener.click();
  await expect(dialog.getByLabel('ETF代码', { exact: true })).toHaveValue('123456');
  await dialog.getByLabel('标的名称', { exact: true }).fill('合成未持有研究ETF');
  await dialog.getByRole('button', { name: '确认添加', exact: true }).click();
  await expect(dialog).not.toBeVisible();
  await expect(
    page.getByRole('status').filter({ hasText: '已添加 合成未持有研究ETF' }),
  ).toBeVisible();
  const targetLink = page.getByRole('link', { name: /123456.*合成未持有研究ETF/ });
  await expect(targetLink).toHaveAttribute('href', '/targets/123456');
  await page.screenshot({ path: test.info().outputPath('data-list-desktop.png'), fullPage: true });
  await targetLink.click();
  await expect(page).toHaveURL(/\/targets\/123456$/);
  await expect(
    page.getByRole('heading', { name: '123456 · 合成未持有研究ETF', exact: true }),
  ).toBeVisible();
  await page.reload();
  await expect(
    page.getByRole('heading', { name: '123456 · 合成未持有研究ETF', exact: true }),
  ).toBeVisible();
  await expect(page.getByRole('tab', { name: '趋势与预测', selected: true })).toBeVisible();
  await expect(page.getByText(/暂无已收盘行情/)).toBeVisible();
  await page
    .getByRole('navigation', { name: '面包屑' })
    .getByRole('link', { name: '标的中心' })
    .click();
  const remove = page.getByRole('button', { name: '移出 123456', exact: true });
  const refresh = page.getByRole('button', { name: '更新 123456', exact: true });
  await expect(remove).toHaveText('');
  await expect(remove).toHaveClass(/semi-button-danger/);
  await expect(remove).toHaveClass(/semi-button-light/);
  await expect(refresh).toHaveClass(/semi-button-light/);
  const refreshBackground = await refresh.evaluate((el) => getComputedStyle(el).backgroundColor);
  await expect(remove).toHaveCSS('background-color', refreshBackground);
  for (const control of [refresh, remove]) {
    await expect(control).toHaveCSS('border-top-color', 'rgba(0, 0, 0, 0)');
    await expect(control).toHaveCSS('background-clip', 'border-box');
    await expect(control).toHaveCSS('border-top-width', '1px');
    await expect(control).toHaveCSS('width', '32px');
    await expect(control).toHaveCSS('height', '32px');
  }
  await remove.hover();
  await expect(remove).not.toHaveCSS('background-color', refreshBackground);
  await expect(remove).toHaveCSS('border-top-color', 'rgba(0, 0, 0, 0)');
  await expect(page.getByRole('tooltip').filter({ hasText: '移出 123456' })).toBeVisible();
  await remove.click();
  const confirmation = page.getByRole('dialog', { name: '移出观察列表', exact: true });
  await expect(confirmation.getByRole('button', { name: /^取\s*消$/ })).toBeFocused();
  await expect(confirmation.getByText(/已有行情和研究记录会保留/)).toBeVisible();
  await confirmation.getByRole('button', { name: /^取\s*消$/ }).click();
  await expect(targetLink).toBeVisible();
  await expect(remove).toBeFocused();
  await remove.click();
  await confirmation.getByRole('button', { name: '确认移出', exact: true }).click();
  await expect(targetLink).toHaveCount(0);
  await expect(
    page.getByRole('status').filter({ hasText: '已从观察列表移出 123456' }),
  ).toBeVisible();
  const accountAfter = await (await request.get('/api/v1/portfolio')).json();
  expect(accountAfter.positions).toEqual(accountBefore.positions);
  expect(accountAfter.cash_fen).toBe(accountBefore.cash_fen);
  expect(await (await request.get('/api/v1/ledger')).json()).toEqual(ledgerBefore);
  expect((await request.get('/api/v1/market/123456/research')).status()).toBe(409);
  expect(writes).toEqual([]);
});

test('同页移出标的成功后清除上次添加的上下文警告', async ({ page, request }) => {
  const symbol = '650101';
  const warning = '合成警告：添加后上下文未刷新';
  await page.route('**/api/v1/research-targets', async (route) => {
    if (route.request().method() !== 'POST') return route.continue();
    const response = await route.fetch();
    return route.fulfill({
      response,
      json: { ...(await response.json()), context_warning: warning },
    });
  });
  try {
    await page.goto('/');
    await page.getByRole('button', { name: '添加 ETF', exact: true }).click();
    const add = page.getByRole('dialog', { name: '添加 ETF', exact: true });
    await add.getByLabel('ETF代码').fill(symbol);
    await add.getByLabel('标的名称').fill('合成反馈测试 ETF');
    await add.getByRole('button', { name: '确认添加' }).click();
    const previousWarning = page.getByText(warning, { exact: true });
    await expect(previousWarning).toBeVisible();

    await page.getByRole('button', { name: `移出 ${symbol}`, exact: true }).click();
    await page
      .getByRole('dialog', { name: '移出观察列表' })
      .getByRole('button', { name: '确认移出' })
      .click();
    await expect(
      page.getByRole('status').filter({ hasText: `已从观察列表移出 ${symbol}` }),
    ).toBeVisible();
    await expect(previousWarning).toHaveCount(0);
  } finally {
    await request.delete(`/api/v1/research-targets/${symbol}`);
  }
});

test('列表显示 50 只 ETF 时仍可添加并搜索新标的', async ({ page, request }) => {
  const additionalTargets = Array.from({ length: 48 }, (_, index) => ({
    symbol: String(650000 + index),
    name: `合成观察标的 ${index + 1}`,
    revision: 1,
  }));
  await page.route('**/api/v1/research-targets', async (route) => {
    if (route.request().method() !== 'GET') return route.continue();
    const response = await route.fetch();
    const targets = await response.json();
    return route.fulfill({ response, json: [...targets, ...additionalTargets] });
  });

  const symbol = '650100';
  try {
    await page.goto('/');
    await expect(page.getByText('共 50 条记录', { exact: true })).toBeVisible();
    await expect(page.getByText(/\/ 50 个标的/)).toHaveCount(0);
    await page.getByRole('button', { name: '添加 ETF', exact: true }).click();
    const dialog = page.getByRole('dialog', { name: '添加 ETF', exact: true });
    await dialog.getByLabel('ETF代码').fill(symbol);
    await dialog.getByLabel('标的名称').fill('合成新增 ETF');
    await dialog.getByRole('button', { name: '确认添加' }).click();
    await expect(page.getByText('共 51 条记录', { exact: true })).toBeVisible();
    await page.getByRole('searchbox', { name: '搜索研究标的' }).fill(symbol);
    await expect(page.getByRole('link', { name: /650100.*合成新增 ETF/ })).toBeVisible();
  } finally {
    await request.delete(`/api/v1/research-targets/${symbol}`);
  }
});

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

    const prepared = page.waitForResponse((response) =>
      response.url().endsWith('/workflow/materials/prepare'),
    );
    releasePrepare?.();
    expect((await prepared).status()).toBe(200);
    await expect(update).toBeEnabled();
    await expect(page.getByText('已复用本地有效行情')).toHaveCount(0);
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

test('空列表提供添加弹窗，日历异常和资料读取失败继续可见', async ({ page, request }) => {
  const syncRequests: string[] = [];
  page.on('request', (request) => {
    if (new URL(request.url()).pathname === '/api/v1/sync-runs') syncRequests.push(request.url());
  });
  const inventory = await (await request.get('/api/v1/workflow/materials')).json();
  await page.route('**/api/v1/research-targets', (route) => route.fulfill({ json: [] }));
  await page.route('**/api/v1/workflow/materials', (route) =>
    route.fulfill({
      json: {
        ...inventory,
        materials: [],
        calendar_warning: 'synthetic-calendar-missing',
        calendar_source: null,
        expected_session: null,
      },
    }),
  );
  await page.goto('/');
  await expect(page.getByText('尚无研究标的，点击 + 添加 ETF。', { exact: true })).toBeVisible();
  await expect(page.getByText('日历待核实', { exact: true })).toBeVisible();
  await expect(page.getByText('synthetic-calendar-missing', { exact: true })).toBeVisible();
  await expect(page.getByText(/最近应完成交易日/)).toHaveCount(0);
  await page.getByRole('button', { name: '添加 ETF', exact: true }).click();
  await expect(page.getByRole('dialog', { name: '添加 ETF', exact: true })).toBeVisible();
  await page.keyboard.press('Escape');
  await page.unroute('**/api/v1/workflow/materials');
  await page.route('**/api/v1/workflow/materials', (route) =>
    route.fulfill({
      status: 400,
      json: { code: 'TEST_READ_FAILURE', message: 'synthetic-read-failure' },
    }),
  );
  await page.reload();
  await expect(page.getByRole('alert').filter({ hasText: 'synthetic-read-failure' })).toBeVisible();
  await expect(page.getByText('日历可用', { exact: true })).toHaveCount(0);
  expect(syncRequests).toEqual([]);
});

test('观察列表读取失败不显示空列表或允许添加，行情状态失败仍保留标的行', async ({ page }) => {
  await page.route('**/api/v1/research-targets', (route) =>
    route.fulfill({
      status: 503,
      json: { code: 'TEST_TARGET_READ_FAILURE', message: 'synthetic-target-read-failure' },
    }),
  );
  await page.goto('/');
  await expect(
    page.getByRole('alert').filter({ hasText: 'synthetic-target-read-failure' }),
  ).toBeVisible();
  await expect(page.getByText('尚无研究标的，点击 + 添加 ETF。', { exact: true })).toHaveCount(0);
  await expect(page.getByRole('button', { name: '添加 ETF', exact: true })).toBeDisabled();
  await page.unroute('**/api/v1/research-targets');
  await page.route('**/api/v1/workflow/materials', (route) =>
    route.fulfill({
      status: 503,
      json: { code: 'TEST_MATERIAL_READ_FAILURE', message: 'synthetic-material-read-failure' },
    }),
  );
  await page.reload();
  await expect(page.getByRole('link', { name: /515880.*合成通信测试ETF/ })).toBeVisible();
  await expect(
    page.getByRole('alert').filter({ hasText: 'synthetic-material-read-failure' }),
  ).toBeVisible();
});

test('详情拒绝无效或已移出地址，读取失败不回退其他标的', async ({ page }) => {
  const syncRequests: string[] = [];
  page.on('request', (request) => {
    if (new URL(request.url()).pathname === '/api/v1/sync-runs') syncRequests.push(request.url());
  });
  const breadcrumbs = page.getByRole('navigation', { name: '面包屑', exact: true });
  const current = breadcrumbs.locator('[aria-current="page"]');
  const backToTargets = breadcrumbs.getByRole('link', { name: '标的中心', exact: true });
  for (const { path, heading, explanation } of [
    {
      path: '/targets/not-a-symbol',
      heading: '标的地址无效',
      explanation: 'ETF 代码应为六位数字。',
    },
    {
      path: '/targets/123456',
      heading: '标的不在观察列表中',
      explanation:
        '123456 尚未添加或已移出观察列表。已有行情和研究记录仍保留，可返回列表重新添加。',
    },
  ]) {
    await page.goto(path);
    await expect(page.getByRole('heading', { name: heading, exact: true, level: 1 })).toHaveClass(
      'sr-only',
    );
    await expect(current).toHaveText(heading);
    await expect(current).toBeVisible();
    await expect(page.getByText(explanation, { exact: true })).toBeVisible();
    await backToTargets.press('Enter');
    await expect(page).toHaveURL('/');
  }
  expect(syncRequests).toEqual([]);
  await page.route('**/api/v1/research-targets', (route) =>
    route.fulfill({
      status: 503,
      json: { code: 'TEST_FAILURE', message: 'synthetic-detail-target-failure' },
    }),
  );
  await page.goto('/targets/588170');
  await expect(
    page.getByRole('alert').filter({ hasText: 'synthetic-detail-target-failure' }),
  ).toBeVisible();
  await expect(page.getByRole('button', { name: '更新行情', exact: true })).toHaveCount(0);
});

test('列表分页与详情返回保留浏览位置', async ({ page, request }) => {
  const symbols = Array.from({ length: 9 }, (_, index) => String(629000 + index));
  try {
    for (const symbol of symbols) {
      expect(
        (
          await request.post('/api/v1/research-targets', {
            data: { symbol, name: `合成分页ETF-${symbol}` },
          })
        ).ok(),
      ).toBe(true);
    }
    await page.goto('/');
    await page.getByRole('button', { name: 'Page 2', exact: true }).click();
    await expect(page).toHaveURL(/\/\?page=2$/);
    const target = page.getByRole('link', { name: /629008/ });
    await expect(target).toBeVisible();
    await target.click();
    await expect(page).toHaveURL(/\/targets\/629008$/);
    const dataCrumbs = page.getByRole('navigation', { name: '面包屑', exact: true });
    await expect(dataCrumbs.getByRole('link', { name: '标的中心', exact: true })).toHaveAttribute(
      'href',
      '/?page=2',
    );
    await expect(dataCrumbs.getByRole('link')).toHaveCount(1);
    await dataCrumbs.locator('[aria-current="page"]').click();
    await page.reload();
    await expect(dataCrumbs.getByRole('link', { name: '标的中心', exact: true })).toHaveAttribute(
      'href',
      '/?page=2',
    );

    await page
      .getByRole('navigation', { name: '面包屑', exact: true })
      .getByRole('link', { name: '标的中心', exact: true })
      .click();
    await expect(page).toHaveURL(/\/\?page=2$/);
    await expect(target).toBeVisible();

    await page.setViewportSize({ width: 390, height: 700 });
    await page.goto('/?page=1&q=6290');
    const lowerRow = page.getByRole('link', { name: /629008/ });
    await lowerRow.scrollIntoViewIfNeeded();
    const scroll = await page.evaluate(() => window.scrollY);
    expect(scroll).toBeGreaterThan(0);
    await lowerRow.click();
    await page.getByRole('tab', { name: '行情资料' }).click();
    await dataCrumbs.getByRole('link', { name: '标的中心', exact: true }).click();
    await expect(page).toHaveURL(/\/\?page=1&q=6290$/);
    await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(scroll);
  } finally {
    for (const symbol of symbols) await request.delete(`/api/v1/research-targets/${symbol}`);
  }
});

test('详情面包屑使用真实标的名称，窄屏长名称完整显示且上层可键盘访问', async ({
  page,
  request,
}) => {
  const targets = await (await request.get('/api/v1/research-targets')).json();
  const longName = '合成长名称ETF' + '研究标的'.repeat(9);
  await page.route('**/api/v1/research-targets', (route) =>
    route.fulfill({
      json: targets.map((target: { symbol: string; name: string }) =>
        target.symbol === '515880' ? { ...target, name: longName } : target,
      ),
    }),
  );
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/targets/515880');
  const crumbs = page.getByRole('navigation', { name: '面包屑', exact: true });
  const current = crumbs.locator('[aria-current=page]');
  await expect(current).toHaveText(`515880 · ${longName}`);
  await expect(current).toHaveAttribute('aria-current', 'page');
  await expect(crumbs.getByRole('link')).toHaveCount(1);
  await expect(page.getByRole('link', { name: '返回标的中心', exact: true })).toHaveCount(0);
  expect(await crumbs.evaluate((node) => node.scrollWidth <= node.clientWidth)).toBe(true);
  await expect
    .poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    .toBe(true);
  await page.screenshot({
    path: test.info().outputPath('breadcrumb-long-label-mobile.png'),
    fullPage: true,
  });
  const ancestor = crumbs.getByRole('link', { name: '标的中心', exact: true });
  await ancestor.focus();
  await page.keyboard.press('Enter');
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByRole('heading', { name: '标的中心', exact: true })).toBeVisible();
});

test('数据搜索不逐字新增历史，进入详情和刷新后保留筛选', async ({ page }) => {
  await page.goto('/strategy');
  await page
    .getByRole('navigation', { name: '主导航' })
    .getByRole('link', { name: '标的中心', exact: true })
    .click();
  await expect(page.getByRole('heading', { name: '标的中心', exact: true })).toBeVisible();
  const history = await page.evaluate(() => window.history.length);
  const search = page.getByRole('searchbox', { name: '搜索研究标的' });
  await search.pressSequentially('588170');
  expect(await page.evaluate(() => window.history.length)).toBe(history);
  await page.getByRole('link', { name: /588170.*合成半导体测试ETF/ }).click();
  const crumb = page
    .getByRole('navigation', { name: '面包屑' })
    .getByRole('link', { name: '标的中心', exact: true });
  await expect(crumb).toHaveAttribute('href', '/?q=588170');
  await page.reload();
  await crumb.click();
  await expect(search).toHaveValue('588170');
  await expect(page.getByRole('link', { name: /515880.*合成通信测试ETF/ })).toHaveCount(0);
  await page.reload();
  await expect(search).toHaveValue('588170');
});

test('首页只加载观察列表，旧列表和趋势链接保留对应入口', async ({ page }) => {
  const trendRequests: string[] = [];
  page.on('request', (request) => {
    if (/\/market\/\d+\/research$/.test(new URL(request.url()).pathname)) {
      trendRequests.push(request.url());
    }
  });
  await page.goto('/data?q=588170&page=1');
  await expect(page).toHaveURL(/\/\?q=588170&page=1$/);
  await expect(page.getByRole('link', { name: /588170.*合成半导体测试ETF/ })).toBeVisible();
  await expect(page.getByRole('searchbox')).toHaveValue('588170');
  expect(trendRequests).toEqual([]);
  await page.goto('/?symbol=588170');
  await expect(page).toHaveURL(/\/targets\/588170$/);
  await expect(page.getByRole('tab', { name: '趋势与预测', selected: true })).toBeVisible();
  await expect(
    page.getByRole('navigation', { name: '主导航' }).getByRole('link', { name: '标的中心' }),
  ).toHaveAttribute('aria-current', 'page');
});

test('读取失败可在原地重试，恢复标的列表而不重载页面', async ({ page }) => {
  let fail = true;
  let documents = 0;
  page.on('request', (request) => {
    if (request.isNavigationRequest()) documents++;
  });
  await page.route('**/api/v1/research-targets', (route) =>
    fail
      ? route.fulfill({
          status: 503,
          json: { code: 'TEST_READ', message: 'synthetic-targets-retry' },
        })
      : route.continue(),
  );
  await page.goto('/');
  await expect(
    page.getByRole('alert').filter({ hasText: 'synthetic-targets-retry' }),
  ).toBeVisible();
  fail = false;
  await page.getByRole('button', { name: '重试读取标的', exact: true }).click();
  await expect(page.getByRole('link', { name: /515880.*合成通信测试ETF/ })).toBeVisible();
  expect(documents).toBe(1);
});
