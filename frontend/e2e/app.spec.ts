import { expect, test } from '@playwright/test';
import { seedResearchData } from './fixtures/research-data';

test.beforeAll(seedResearchData);

test('单服务提供真实健康接口，API与私有文件路径不会回退到HTML', async ({ request }) => {
  const health = await request.get('/api/health');
  expect(await health.json()).toEqual({ status: 'ok', database: 'ok' });
  for (const path of [
    '/api/missing',
    '/assets/missing.js',
    '/configs/app.toml',
    '/private/PROJECT_CONTEXT.md',
  ]) {
    const response = await request.get(path, { headers: { Accept: 'text/html' } });
    expect(response.status()).toBe(404);
    expect((await response.json()).code).toBe('NOT_FOUND');
  }
});

test('连接错误可重试，完成后保留键盘焦点', async ({ page }) => {
  await page.route('**/api/v1/health', (route) =>
    route.fulfill({
      status: 503,
      contentType: 'application/json',
      body: JSON.stringify({
        code: 'TEST_UNAVAILABLE',
        message: 'synthetic network test',
        details: [],
        request_id: 'synthetic-request',
      }),
    }),
  );
  await page.goto('/');
  const retry = page.getByRole('button', { name: '连接失败', exact: true });
  await expect(retry).toBeVisible();
  await expect(retry).toHaveText('');
  await page.unroute('**/api/v1/health');
  await retry.focus();
  await page.keyboard.press('Enter');
  const ready = page.getByRole('button', { name: '服务已连接', exact: true });
  await expect(ready).toBeVisible();
  await expect(ready).toHaveText('');
  await expect(ready).toBeFocused();
});

test('页面空闲不轮询或采集，手动刷新仍读取本地结果', async ({ page }) => {
  await page.clock.install();
  const calls: string[] = [];
  const writes: string[] = [];
  page.on('request', (request) => {
    if (new URL(request.url()).pathname.startsWith('/api/')) {
      calls.push(request.url());
      if (request.method() !== 'GET') writes.push(request.url());
    }
  });
  await page.goto('/targets/515880');
  await expect(page.getByRole('button', { name: '服务已连接', exact: true })).toBeVisible();
  await expect(page.getByRole('heading', { name: '当前趋势状态', exact: true })).toBeVisible();
  const before = [...calls];
  await page.clock.fastForward('02:00');
  expect(calls).toEqual(before);
  const refresh = page.getByRole('button', { name: '刷新本地结果', exact: true });
  await expect(refresh).toBeHidden();
  await page.getByText('趋势依据与数据质量', { exact: true }).click();
  const refreshed = page.waitForResponse((response) =>
    /\/api\/v1\/market\/\d+\/research$/.test(new URL(response.url()).pathname),
  );
  await refresh.click();
  expect((await refreshed).status()).toBe(200);
  expect(calls.length).toBe(before.length + 1);
  expect(writes).toEqual([]);
});

test('折叠侧栏保留品牌可访问名称，移动导航提供可见关闭按钮', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: '切换导航' }).click();
  const home = page.getByRole('link', { name: 'Trendfolio 首页', exact: true });
  await expect(home).toBeVisible();
  const icon = home.locator('svg');
  const box = await icon.boundingBox();
  const link = await home.boundingBox();
  expect(box).not.toBeNull();
  expect(link).not.toBeNull();
  if (box && link) {
    expect(box.x).toBeGreaterThanOrEqual(link.x);
    expect(box.x + box.width).toBeLessThanOrEqual(link.x + link.width);
  }
  await page.setViewportSize({ width: 390, height: 844 });
  const toggle = page.getByRole('button', { name: '切换导航' });
  await toggle.click();
  const drawer = page.getByRole('dialog', { name: '主导航' });
  await drawer.getByRole('button', { name: '关闭', exact: true }).click();
  await expect(drawer).not.toBeVisible();
  await expect(toggle).toBeFocused();
});

test('顶栏和列表在手机、桌面和宽屏对齐', async ({ page }) => {
  await page.goto('/');
  const main = page.getByRole('main');
  const toolbar = main.locator('header.page-toolbar');
  const list = main.getByRole('region', { name: 'ETF 观察列表' });
  const sections = [page.getByRole('banner'), main];
  await expect(list).toBeVisible();
  await expect(page.getByText('趋势规则未经样本外回测，研究结果仅供参考。')).toHaveCount(0);

  for (const { width, gutter } of [
    { width: 1280, gutter: 24 },
    { width: 1920, gutter: 24 },
    { width: 390, gutter: 16 },
  ]) {
    await page.setViewportSize({ width, height: 844 });
    const columnWidth = await page
      .locator('.app-column')
      .evaluate((element) => element.clientWidth);
    const inset = gutter + Math.max(0, (columnWidth - 1440) / 2);
    for (const section of sections) {
      await expect(section).toHaveCSS('padding-inline-start', `${inset}px`);
      await expect(section).toHaveCSS('padding-inline-end', `${inset}px`);
    }
    await expect(main).toHaveCSS('padding-block-start', '16px');
    await expect
      .poll(async () => {
        const [toolbarBox, listBox] = await Promise.all([
          toolbar.boundingBox(),
          list.boundingBox(),
        ]);
        return toolbarBox && listBox ? listBox.y - toolbarBox.y - toolbarBox.height : null;
      })
      .toBe(16);
  }
});

test('主导航页面可直达并刷新', async ({ page }) => {
  const errors: string[] = [];
  page.on('pageerror', (error) => errors.push(error.message));
  for (const [path, heading] of [
    ['/', '标的中心'],
    ['/strategy', '策略中心'],
    ['/chat', 'Codex 对话'],
    ['/settings', '本地设置'],
  ] as const) {
    await page.goto(path);
    const pageHeading = page.getByRole('heading', { name: heading, exact: true, level: 1 });
    const current = page.getByRole('navigation', { name: '面包屑' }).locator('[aria-current=page]');
    await expect(pageHeading).toHaveClass('sr-only');
    await expect(current).toHaveText(heading);
    await expect(current).toBeVisible();
    await page.reload();
    await expect(pageHeading).toHaveClass('sr-only');
    await expect(current).toHaveText(heading);
  }
  await expect(page.getByRole('button', { name: '服务已连接', exact: true })).toBeVisible();
  await expect(page).toHaveTitle('Trendfolio · ETF波段与趋势预测');
  await expect(page.getByRole('navigation', { name: '主导航' }).getByRole('link')).toHaveCount(4);
  await expect(
    page.getByRole('navigation').getByRole('link', { name: /策略中心/ }),
  ).toHaveAttribute('href', '/strategy');
  await expect(
    page.getByRole('navigation').getByRole('link', { name: /资料与上下文/ }),
  ).toHaveCount(0);
  await expect(page.getByRole('navigation').getByRole('link', { name: /持仓参考/ })).toHaveCount(0);
  await expect(page.getByRole('navigation').getByRole('link', { name: '历史记录' })).toHaveCount(0);
  await expect(page.getByRole('link', { name: '本地设置', exact: true })).toHaveAttribute(
    'aria-current',
    'page',
  );
  expect(errors).toEqual([]);
});

test('窄屏导航支持键盘关闭和焦点返回，搜索不修改观察列表', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/strategy');
  const toggle = page.getByRole('button', { name: '切换导航', exact: true });
  await toggle.click();
  const drawer = page.getByRole('dialog');
  await expect(drawer).toBeVisible();
  await expect(drawer.getByRole('navigation', { name: '主导航' }).getByRole('link')).toHaveCount(4);
  await page.keyboard.press('Escape');
  await expect(drawer).not.toBeVisible();
  await expect(toggle).toBeFocused();
  await toggle.click();
  await drawer.getByRole('link', { name: '标的中心', exact: true }).click();
  await expect(drawer).not.toBeVisible();
  await expect(page.getByRole('main')).toBeFocused();
  await page.getByRole('searchbox', { name: '搜索研究标的' }).fill('588170');
  const list = page.getByRole('region', { name: 'ETF 观察列表' });
  await expect(list.getByRole('link', { name: /588170/ })).toBeVisible();
  await expect(list.getByRole('link', { name: /515880/ })).toHaveCount(0);
});
