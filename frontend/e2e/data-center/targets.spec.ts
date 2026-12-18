import { expect, test } from '@playwright/test';
import { seedResearchData } from '../fixtures/research-data';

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
