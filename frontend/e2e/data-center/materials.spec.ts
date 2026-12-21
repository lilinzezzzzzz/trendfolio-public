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
