import { expect, test } from '@playwright/test';
import { seedResearchData } from './fixtures/research-data';

test.beforeAll(seedResearchData);

test('服务未启用令牌时省略会话连接，不读取研究偏好', async ({ page }) => {
  const preferenceRequests: string[] = [];
  page.on('request', (request) => {
    if (request.url().includes('/preferences')) preferenceRequests.push(request.url());
  });
  await page.addInitScript(() => sessionStorage.setItem('trendfolio-token', 'synthetic-old-token'));
  const probe = page.waitForResponse(
    (response) =>
      new URL(response.url()).pathname === '/api/v1/health' &&
      !response.request().headers().authorization,
  );
  await page.goto('/settings');
  expect((await probe).status()).toBe(200);
  await expect(page.getByRole('heading', { name: '本地设置', exact: true })).toBeVisible();
  await expect(page.getByRole('main').getByRole('heading', { level: 2 })).toHaveText([
    '本地 Agent 连接',
    '本地配置',
  ]);
  await expect(page.getByLabel('会话访问令牌', { exact: true })).toHaveCount(0);
  await expect(page.getByRole('spinbutton')).toHaveCount(0);
  expect(preferenceRequests).toEqual([]);
  await page.screenshot({ path: test.info().outputPath('settings-desktop.png'), fullPage: true });
});

test('服务要求令牌时可填写、使用和清除会话令牌', async ({ page }) => {
  await page.route('**/api/v1/health', (route) => {
    if (route.request().headers().authorization === 'Bearer synthetic-session-token') {
      return route.fulfill({
        json: { status: 'ok', version: '0.0.0', mode: 'synthetic-test' },
      });
    }
    return route.fulfill({
      status: 401,
      json: { code: 'UNAUTHORIZED', message: '需要有效API令牌' },
    });
  });
  await page.goto('/settings');
  const token = page.getByLabel('会话访问令牌', { exact: true });
  await token.fill('synthetic-session-token');
  await page.getByRole('button', { name: /^应\s*用$/ }).click();
  await expect(page.getByText('会话令牌已更新', { exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: '服务已连接', exact: true })).toBeVisible();
  expect(await page.evaluate(() => sessionStorage.getItem('trendfolio-token'))).toBe(
    'synthetic-session-token',
  );
  await token.fill('');
  await page.getByRole('button', { name: /^应\s*用$/ }).click();
  await expect(page.getByRole('button', { name: '连接失败', exact: true })).toBeVisible();
  await expect(token).toBeVisible();
  expect(await page.evaluate(() => sessionStorage.getItem('trendfolio-token'))).toBeNull();
});
