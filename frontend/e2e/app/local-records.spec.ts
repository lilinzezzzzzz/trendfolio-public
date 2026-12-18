import { readFile } from 'node:fs/promises';
import { expect, test } from '@playwright/test';
import { seedResearchData } from '../fixtures/research-data';

test.beforeAll(seedResearchData);

test('本地研究上下文保留笔记索引与来源版本，归档和账本不受影响', async ({ request }) => {
  const before = await (await request.get('/api/v1/portfolio')).json();
  const ledger = await (await request.get('/api/v1/ledger')).json();
  const source = await (await request.get('/api/v1/workflow/context')).json();
  const body = '合成E2E研究笔记：只用于验证留档与连续上下文，不代表真实投资建议或已执行交易。';
  const saved = await request.post('/api/v1/workflow/notes', {
    data: {
      request_id: 'synthetic-e2e-local-note',
      category: 'analysis',
      author: 'agent',
      body,
      context_version: source.context_version,
    },
  });
  expect(saved.status()).toBe(201);
  const note = (await saved.json()).note;
  expect(note.body).toBe(body);
  const context = await (await request.get('/api/v1/workflow/context')).json();
  const reference = context.recent_notes[0];
  expect(reference).toMatchObject({
    id: note.id,
    context_version: source.context_version,
  });
  expect(reference).not.toHaveProperty('body');
  expect(reference.note_file).toEqual(expect.any(String));
  expect(JSON.parse(await readFile(reference.note_file, 'utf8'))).toMatchObject({
    id: note.id,
    body,
    context_version: source.context_version,
  });
  expect(context).not.toHaveProperty('account');
  const after = await (await request.get('/api/v1/portfolio')).json();
  expect(after.cash_fen).toBe(before.cash_fen);
  expect(await (await request.get('/api/v1/ledger')).json()).toEqual(ledger);
});

test('旧账户页面显示页面不存在，兼容接口仍可读取账户和账本', async ({ page, request }) => {
  const account = await (await request.get('/api/v1/portfolio')).json();
  const ledger = await (await request.get('/api/v1/ledger')).json();
  const accountRequests: string[] = [];
  page.on('request', (request) => {
    if (['/api/v1/portfolio', '/api/v1/ledger'].includes(new URL(request.url()).pathname)) {
      accountRequests.push(request.url());
    }
  });
  const unavailable = page.getByRole('heading', { name: '页面不存在', exact: true });
  for (const path of ['/holdings', '/ledger']) {
    await page.goto(path);
    await expect(page).toHaveURL(path);
    await expect(unavailable).toBeVisible();
    await page.reload();
    await expect(unavailable).toBeVisible();
  }
  await page.setViewportSize({ width: 390, height: 844 });
  await expect
    .poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    .toBe(true);
  const home = page.getByRole('link', { name: '返回标的中心', exact: true });
  await home.focus();
  await page.keyboard.press('Enter');
  await expect(page.getByRole('heading', { name: '标的中心', exact: true })).toBeVisible();
  await page.getByRole('button', { name: '切换导航' }).click();
  await expect(
    page.getByRole('navigation').getByRole('link', { name: /标的中心/ }),
  ).toHaveAttribute('aria-current', 'page');
  await page.keyboard.press('Escape');
  expect(accountRequests).toEqual([]);
  // 响应生成时间随请求变化；主动覆盖跨秒场景，其余账户字段仍须完全一致。
  await expect
    .poll(async () => (await (await request.get('/api/v1/portfolio')).json()).generated_at)
    .not.toBe(account.generated_at);
  expect(await (await request.get('/api/v1/portfolio')).json()).toEqual({
    ...account,
    generated_at: expect.any(String),
  });
  expect(await (await request.get('/api/v1/ledger')).json()).toEqual(ledger);
});
