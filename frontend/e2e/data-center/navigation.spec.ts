import { expect, test } from '@playwright/test';
import { seedResearchData } from '../fixtures/research-data';

test.beforeAll(seedResearchData);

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
