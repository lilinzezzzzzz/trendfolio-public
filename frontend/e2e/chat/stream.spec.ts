import { expect, test } from '@playwright/test';

test('重新打开会话回读新消息，页内离开时已发送的请求继续完成', async ({ page, request }) => {
  expect((await request.put('/api/v1/agent/connection', { data: { harness: 'codex' } })).ok()).toBe(
    true,
  );
  const id = '00000000-0000-7000-8000-000000000013';
  const conversation = { id, title: '合成同步会话', updated_at: '2026-11-23T08:00:00Z' };
  const messages = [{ id: 'first', role: 'user', text: '合成首条消息' }];
  let lastTurn = 'interrupted';
  let finishReply: (() => void) | undefined;
  const replying = new Promise<void>((resolve) => {
    finishReply = resolve;
  });
  await page.route('**/api/v1/agent/conversations', (route) =>
    route.fulfill({ json: { conversations: [conversation], next_cursor: null } }),
  );
  await page.route(`**/api/v1/agent/conversations/${id}`, (route) =>
    route.fulfill({
      json: { conversation, messages, last_turn_status: lastTurn, next_cursor: null },
    }),
  );
  await page.route('**/api/v1/agent/messages/stream', async (route) => {
    await replying;
    messages.push({ id: 'later', role: 'assistant', text: '离开页面后完成的回复' });
    return route.fulfill({
      contentType: 'application/jsonl',
      body: JSON.stringify({ type: 'completed', conversation_id: id }) + '\n',
    });
  });

  await page.goto('/chat');
  const open = page.getByRole('link', { name: '合成同步会话', exact: true });
  const back = page
    .getByRole('navigation', { name: '面包屑' })
    .getByRole('link', { name: 'Codex 对话', exact: true });
  await open.click();
  await expect(page.getByText('上一轮已中断，未生成完整回复')).toBeVisible();
  await back.click();
  lastTurn = 'completed';
  messages.push({ id: 'desktop', role: 'assistant', text: '桌面新增的回复' });
  await open.click();
  await expect(page.getByText('桌面新增的回复')).toBeVisible();
  await expect(page.getByText('上一轮已中断，未生成完整回复')).toHaveCount(0);

  const response = page.waitForResponse('**/api/v1/agent/messages/stream');
  try {
    await page.getByRole('textbox', { name: '消息' }).fill('合成追问');
    await page.getByRole('button', { name: '发送', exact: true }).click();
    await expect(page.getByText('Codex 正在回复')).toBeVisible();
    await back.click();
  } finally {
    finishReply?.();
  }
  expect((await response).status()).toBe(200);
  await expect(page).toHaveURL(/\/chat$/);
  await open.click();
  await expect(page.getByText('离开页面后完成的回复')).toBeVisible();

  let releaseStoppedRequest: (() => void) | undefined;
  const stoppedRequest = new Promise<void>((resolve) => {
    releaseStoppedRequest = resolve;
  });
  await page.route('**/api/v1/agent/messages/stream', async (route) => {
    await stoppedRequest;
    await route.abort().catch(() => {});
  });
  const input = page.getByRole('textbox', { name: '消息' });
  await input.fill('待停止的合成追问');
  await input.press('Enter');
  try {
    await expect(page.getByText('Codex 正在回复')).toBeVisible();
    await page.getByRole('button', { name: '停止', exact: true }).click();
    await expect(page.getByText('已请求停止回复。')).toBeVisible();
    await expect(page.getByRole('button', { name: '发送', exact: true })).toBeEnabled();
    await expect(input).toHaveValue('待停止的合成追问');
  } finally {
    releaseStoppedRequest?.();
  }
  expect((await request.put('/api/v1/agent/connection', { data: { harness: null } })).ok()).toBe(
    true,
  );
});

test('Codex 在完成前逐段显示 Markdown，结束后合并持久消息', async ({ page, request }) => {
  expect((await request.put('/api/v1/agent/connection', { data: { harness: 'codex' } })).ok()).toBe(
    true,
  );
  const id = '00000000-0000-7000-8000-000000000021';
  const conversation = { id, title: '合成流式会话', updated_at: '2026-11-24T00:00:00Z' };
  const question = { id: 'user', role: 'user', text: '合成流式提问' };
  const firstText = '### 合成流式标题\n\n- **第一段**\n';
  const reply = { id: 'answer', role: 'assistant', text: firstText + '- 最终版本\n' };
  let completed = false;
  await page.route(`**/api/v1/agent/conversations/${id}`, (route) =>
    route.fulfill({
      json: { conversation, messages: completed ? [question, reply] : [], next_cursor: null },
    }),
  );
  await page.addInitScript(
    ({ id, question, reply, firstText }) => {
      const fetchOriginal = window.fetch.bind(window);
      window.fetch = (input, init) => {
        if (input !== '/api/v1/agent/messages/stream') return fetchOriginal(input, init);
        const encoder = new TextEncoder();
        const body = new ReadableStream({
          start(controller) {
            const frame = (value: object) => encoder.encode(JSON.stringify(value) + '\n');
            controller.enqueue(frame({ type: 'message', message: question }));
            const partial = frame({ type: 'delta', message_id: reply.id, text: firstText });
            const utf8Split = partial.findIndex((byte) => byte >= 0xe0) + 1;
            controller.enqueue(partial.slice(0, utf8Split));
            controller.enqueue(partial.slice(utf8Split));
            window.addEventListener(
              'synthetic-codex-complete',
              () => {
                controller.enqueue(frame({ type: 'message', message: reply }));
                controller.enqueue(frame({ type: 'completed', conversation_id: id }));
                controller.close();
              },
              { once: true },
            );
          },
        });
        return Promise.resolve(
          new Response(body, { headers: { 'Content-Type': 'application/jsonl' } }),
        );
      };
    },
    { id, question, reply, firstText },
  );

  await page.goto(`/chat/conversations/${id}`);
  await expect(page.getByRole('heading', { name: conversation.title })).toBeAttached();
  const composer = page.getByRole('textbox', { name: '消息' });
  await composer.fill(question.text);
  await composer.press('Enter');
  const transcript = page.getByRole('log', { name: '消息' });
  const heading = transcript.getByRole('heading', { name: '合成流式标题' });
  await expect(heading).toBeVisible();
  await expect(transcript.locator('strong').filter({ hasText: '第一段' })).toBeVisible();
  await expect(page.getByRole('button', { name: '停止' })).toBeVisible();
  await expect(transcript.getByText('最终版本')).toHaveCount(0);
  completed = true;
  await page.evaluate(() => window.dispatchEvent(new Event('synthetic-codex-complete')));
  await expect(transcript.getByText('最终版本')).toBeVisible();
  await expect(heading).toHaveCount(1);
  await expect(transcript.getByText(question.text)).toHaveCount(1);
  await expect(composer).toHaveValue('');
  expect((await request.put('/api/v1/agent/connection', { data: { harness: null } })).ok()).toBe(
    true,
  );
});
