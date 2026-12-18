import { expect, test } from '@playwright/test';

test('Codex 对话通过键盘提交并复用会话，输入法选词不触发发送', async ({ page }) => {
  const messages: unknown[] = [];
  await page.route('**/api/v1/chat/messages', (route) => {
    messages.push(route.request().postDataJSON());
    return route.fulfill({
      json: { conversation_id: 'synthetic-chat', reply: `合成回复 ${messages.length}` },
    });
  });
  await page.goto('/chat/temporary');
  const input = page.getByRole('textbox', { name: '消息' });
  await input.fill('第一条合成消息');
  await input.dispatchEvent('keydown', { key: 'Enter', isComposing: true });
  expect(messages).toEqual([]);
  await input.press('Shift+Enter');
  await input.press('Enter');
  await expect(page.getByText('合成回复 1')).toBeVisible();
  await input.fill('合成追问');
  await page.getByRole('button', { name: '发送', exact: true }).click();
  await expect(page.getByText('合成回复 2')).toBeVisible();
  expect(messages).toEqual([
    { message: '第一条合成消息' },
    { message: '合成追问', conversation_id: 'synthetic-chat' },
  ]);
  const create = page.getByRole('button', { name: '新建对话', exact: true });
  await create.hover();
  await expect(page.getByRole('tooltip').filter({ hasText: '新建对话' })).toBeVisible();
  await create.click();
  await expect(page.getByText('合成回复 1')).toHaveCount(0);
  await expect(input).toBeFocused();
});

test('Codex 未登录时反馈原因并保留草稿', async ({ page }) => {
  await page.route('**/api/v1/chat/messages', (route) =>
    route.fulfill({
      status: 503,
      json: { code: 'CODEX_LOGIN_REQUIRED', message: '请先登录 Trendfolio 专用的本地 Codex。' },
    }),
  );
  await page.goto('/chat/temporary');
  const input = page.getByRole('textbox', { name: '消息' });
  await input.fill('合成登录探测');
  await page.getByRole('button', { name: '发送', exact: true }).click();
  await expect(page.getByText('请先登录 Trendfolio 专用的本地 Codex。')).toBeVisible();
  await expect(input).toHaveValue('合成登录探测');
});
