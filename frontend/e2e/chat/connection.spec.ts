import { expect, test } from '@playwright/test';

test('本机 Codex 保存启用和停用状态，连接检查失败后可重试', async ({ page, request }) => {
  const reset = await request.put('/api/v1/agent/connection', { data: { harness: null } });
  expect(reset.ok()).toBe(true);
  const connection = await reset.json();
  let requests = 0;
  let rejectSave = true;
  let rejectCheck = true;
  await page.route('**/api/v1/agent/connection', (route) => {
    if (route.request().method() !== 'PUT' || !rejectSave) return route.continue();
    rejectSave = false;
    return route.fulfill({
      status: 503,
      json: { code: 'TEST_SAVE_FAILED', message: '合成设置保存失败' },
    });
  });
  await page.route('**/api/v1/agent/conversations', (route) => {
    requests += 1;
    if (rejectCheck) {
      return route.fulfill({
        status: 503,
        json: { code: 'TEST_CONNECTION_FAILED', message: '合成 Codex 连接失败' },
      });
    }
    return route.fulfill({ json: { conversations: [], next_cursor: null } });
  });
  await page.goto('/settings');
  await expect(page.getByText(connection.project_directory, { exact: true })).toBeVisible();
  await expect(page.getByRole('textbox', { name: '项目目录' })).toHaveCount(0);
  const desktop = page.viewportSize();
  await page.setViewportSize({ width: 320, height: 844 });
  await expect
    .poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    .toBe(true);
  if (desktop) await page.setViewportSize(desktop);
  const enable = page.getByRole('switch', { name: '启用本机 Codex' });
  await expect(enable).not.toBeChecked();
  await expect(page.getByRole('status').filter({ hasText: '已停用' })).toBeVisible();
  await enable.press('Space');
  await expect(page.getByRole('alert').filter({ hasText: '合成设置保存失败' })).toBeVisible();
  await expect(enable).not.toBeChecked();
  expect(requests).toBe(0);
  await enable.press('Space');
  await expect(enable).toBeChecked();
  await expect(page.getByRole('status').filter({ hasText: '连接检查失败' })).toBeVisible();
  await expect(page.getByRole('alert').filter({ hasText: '合成 Codex 连接失败' })).toBeVisible();
  const openProject = page.getByRole('link', { name: '在 Codex App 中打开', exact: true });
  await expect(openProject).toHaveAttribute(
    'href',
    `codex://threads/new?${new URLSearchParams({ path: connection.project_directory })}`,
  );
  expect(requests).toBe(1);
  rejectCheck = false;
  await page.getByRole('button', { name: '检查连接' }).click();
  await expect(
    page.getByRole('status').filter({ hasText: '可读取 Trendfolio 会话' }),
  ).toBeVisible();
  expect(requests).toBe(2);
  await page.reload();
  await expect(enable).toBeChecked();
  await expect(page.getByRole('status').filter({ hasText: '待检查' })).toBeVisible();
  await enable.press('Space');
  await expect(enable).not.toBeChecked();
  await expect(page.getByRole('status').filter({ hasText: '已停用' })).toBeVisible();
  expect(requests).toBe(2);
  expect((await (await request.get('/api/v1/agent/connection')).json()).harness).toBeNull();
});
