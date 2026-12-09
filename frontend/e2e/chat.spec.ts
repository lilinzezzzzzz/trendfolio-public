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

test('项目会话列表提供新建入口和桌面深链接，刷新页面会重新读取数据', async ({ page, request }) => {
  const connectionReads: string[] = [];
  page.on('request', (sent) => {
    if (sent.method() === 'GET' && new URL(sent.url()).pathname === '/api/v1/agent/connection') {
      connectionReads.push(sent.url());
    }
  });
  expect((await request.put('/api/v1/agent/connection', { data: { harness: null } })).ok()).toBe(
    true,
  );
  await page.goto('/chat');
  await expect(page.getByRole('link', { name: '在本地设置选择 Codex' })).toHaveAttribute(
    'href',
    '/settings',
  );
  expect((await request.put('/api/v1/agent/connection', { data: { harness: 'codex' } })).ok()).toBe(
    true,
  );
  const threadId = '00000000-0000-7000-8000-000000000001';
  let title = '合成项目会话';
  let listUnavailable = true;
  await page.route('**/api/v1/agent/conversations', (route) => {
    if (listUnavailable) {
      return route.fulfill({
        status: 503,
        json: { code: 'AGENT_UNAVAILABLE', message: '合成会话读取失败' },
      });
    }
    return route.fulfill({
      json: {
        conversations: [{ id: threadId, title, updated_at: '2026-11-23T08:00:00Z' }],
        next_cursor: null,
      },
    });
  });
  await page.reload();
  const failure = page.getByRole('alert').filter({ hasText: '合成会话读取失败' });
  await expect(failure).toBeVisible();
  await expect(page.getByRole('link', { name: '新建对话', exact: true })).toBeVisible();
  listUnavailable = false;
  await failure.getByRole('button', { name: '重试', exact: true }).click();
  await expect(page.getByRole('link', { name: '合成项目会话', exact: true })).toHaveAttribute(
    'href',
    `/chat/conversations/${threadId}`,
  );
  await expect(
    page.getByRole('link', { name: '在 Codex App 中打开 合成项目会话' }),
  ).toHaveAttribute('href', `codex://threads/${threadId}`);
  const header = page.getByRole('main').locator('header.page-toolbar');
  const breadcrumbs = header.getByRole('navigation', { name: '面包屑' });
  const actions = header.getByRole('group', { name: '会话列表操作', exact: true });
  const create = actions.getByRole('link', { name: '新建对话', exact: true });
  const table = page.getByRole('region', { name: '项目会话', exact: true });
  await expect(header.getByRole('button', { name: '刷新会话', exact: true })).toHaveCount(0);
  await expect(create).toHaveClass(/semi-button-light/);
  await expect(create).toHaveAttribute('href', '/chat/conversations');
  await expect(create).toHaveCSS('width', '32px');
  await expect(create).toHaveCSS('height', '32px');
  await expect(create).toHaveCSS('border-top-width', '1px');
  await page.setViewportSize({ width: 320, height: 844 });
  await expect
    .poll(async () => {
      const [crumbBox, createBox, tableBox] = await Promise.all([
        breadcrumbs.boundingBox(),
        create.boundingBox(),
        table.boundingBox(),
      ]);
      if (!crumbBox || !createBox || !tableBox) return null;
      return {
        belowBreadcrumbs: createBox.y >= crumbBox.y + crumbBox.height,
        alignedRight: Math.abs(createBox.x + createBox.width - tableBox.x - tableBox.width) <= 1,
      };
    })
    .toEqual({ belowBreadcrumbs: true, alignedRight: true });
  await expect(page.getByRole('link', { name: '在 Codex App 中新建' })).toHaveCount(0);
  title = '刷新后的合成项目会话';
  await page.reload();
  await expect(table.getByRole('link', { name: title, exact: true })).toBeVisible();
  expect(connectionReads).toEqual([]);

  await page.setViewportSize({ width: 1280, height: 844 });
  const navigation = page.getByRole('navigation', { name: '主导航' });
  await navigation.getByRole('link', { name: '本地设置', exact: true }).click();
  const enable = page.getByRole('switch', { name: '启用本机 Codex' });
  await expect(enable).toBeChecked();
  await enable.press('Space');
  await expect(page.getByRole('status').filter({ hasText: '已停用' })).toBeVisible();
  await page.unroute('**/api/v1/agent/conversations');
  await navigation.getByRole('link', { name: 'Codex 对话', exact: true }).click();
  await expect(page.getByRole('link', { name: '在本地设置选择 Codex' })).toBeVisible();
  await expect(table).toHaveCount(0);
});

test('项目会话可在网页读取、续聊和新建，刷新后仍可查看', async ({ page, request }) => {
  const desktopViewport = { width: 1600, height: 900 };
  await page.setViewportSize(desktopViewport);
  expect((await request.put('/api/v1/agent/connection', { data: { harness: 'codex' } })).ok()).toBe(
    true,
  );
  const existing = '00000000-0000-7000-8000-000000000011';
  const created = '00000000-0000-7000-8000-000000000012';
  const updated = '2026-11-23T08:00:00Z';
  const existingMessages = [
    {
      id: 'stored',
      role: 'assistant',
      text: [
        '已保存的桌面回复',
        '',
        '### 合成消息标题',
        '',
        '- **合成列表项**',
        '',
        '> 合成引用',
        '',
        '| 标的 | 状态 |',
        '| --- | --- |',
        '| 合成标的 | 已完成 |',
        '',
        '```text',
        Array.from({ length: 32 }, () => '合成长代码'.repeat(32)).join('\n'),
        '```',
        '',
        '![合成图像](https://example.invalid/synthetic.png)',
      ].join('\n'),
    },
  ];
  const history: Record<string, { id: string; role: string; text: string }[]> = {
    [existing]: existingMessages,
  };
  const sent: unknown[] = [];
  const summary = (id: string) => ({
    id,
    title: id === existing ? '已有项目会话' : '新项目会话',
    updated_at: updated,
  });
  await page.route('**/api/v1/agent/conversations', (route) =>
    route.fulfill({
      json: { conversations: Object.keys(history).map(summary), next_cursor: null },
    }),
  );
  await page.route('**/api/v1/agent/conversations/*', (route) => {
    const url = new URL(route.request().url());
    const id = url.pathname.split('/').at(-1) ?? '';
    const isExisting = id === existing;
    const older = isExisting && url.searchParams.has('cursor');
    return route.fulfill({
      json: {
        conversation: summary(id),
        messages: older
          ? [{ id: 'older', role: 'user', text: '较早的合成提问' }]
          : (history[id] ?? []),
        next_cursor: isExisting && !older ? 'synthetic-older' : null,
      },
    });
  });
  await page.route('**/api/v1/agent/messages/stream', (route) => {
    const payload = route.request().postDataJSON();
    sent.push(payload);
    const id = payload.conversation_id ?? created;
    const answer = `网页回复 ${sent.length}`;
    history[id] = [
      ...(history[id] ?? []),
      { id: `user-${sent.length}`, role: 'user', text: payload.message },
      { id: `assistant-${sent.length}`, role: 'assistant', text: answer },
    ];
    return route.fulfill({
      contentType: 'application/jsonl',
      body: JSON.stringify({ type: 'completed', conversation_id: id }) + '\n',
    });
  });

  await page.goto('/chat');
  await page.getByRole('link', { name: '已有项目会话', exact: true }).click();
  await expect(page.getByText('已保存的桌面回复')).toBeVisible();
  const transcript = page.getByRole('log', { name: '消息' });
  const thread = page.getByRole('region', { name: '项目对话内容' });
  const composer = thread.locator('form');
  const input = composer.getByRole('textbox', { name: '消息' });
  const conversationWidth = () =>
    thread.evaluate((element) => element.getBoundingClientRect().width);
  await expect
    .poll(async () => {
      const [threadBox, composerBox, contentWidth] = await Promise.all([
        thread.boundingBox(),
        composer.boundingBox(),
        page.getByRole('main').evaluate((main) => {
          const { paddingLeft, paddingRight } = getComputedStyle(main);
          return main.clientWidth - parseFloat(paddingLeft) - parseFloat(paddingRight);
        }),
      ]);
      return {
        standardWidth: threadBox !== null && Math.abs(threadBox.width - contentWidth * 0.86) < 2,
        composerAtBottom:
          composerBox !== null &&
          Math.abs(desktopViewport.height - composerBox.y - composerBox.height - 16) < 2,
      };
    })
    .toEqual({ standardWidth: true, composerAtBottom: true });
  const widthSelect = page.getByRole('combobox', { name: '对话宽度' });
  await expect(widthSelect).toHaveText('标准');
  const initialStandardWidth = await conversationWidth();
  await widthSelect.click();
  await page.getByRole('option', { name: '铺满', exact: true }).click();
  await expect.poll(conversationWidth).toBeGreaterThan(initialStandardWidth + 40);
  const fullWidth = await conversationWidth();
  await widthSelect.click();
  await page.getByRole('option', { name: '窄', exact: true }).click();
  await expect.poll(conversationWidth).toBeCloseTo(fullWidth * 0.72, 0);
  await page.reload();
  await expect(widthSelect).toHaveText('窄');
  await expect.poll(conversationWidth).toBeCloseTo(fullWidth * 0.72, 0);
  await widthSelect.click();
  await page.getByRole('option', { name: '标准', exact: true }).click();
  await expect.poll(conversationWidth).toBeCloseTo(fullWidth * 0.86, 0);
  await expect
    .poll(() =>
      transcript.evaluate((element) => ({
        fillsAvailableHeight: element.clientHeight > innerHeight * 0.55,
        scrolls: element.scrollHeight > element.clientHeight,
      })),
    )
    .toEqual({ fillsAvailableHeight: true, scrolls: true });
  const messageText = transcript.getByText('已保存的桌面回复', { exact: true });
  await expect(messageText).toHaveCSS('font-size', '14px');
  await expect(messageText).toHaveCSS('line-height', '23.1px');
  await expect(messageText).toHaveCSS('margin-block-end', '10px');
  await expect(transcript).toHaveCSS('row-gap', '14px');
  await expect(transcript.getByRole('heading', { name: '合成消息标题' })).toBeAttached();
  await expect(transcript.getByRole('listitem')).toHaveText('合成列表项');
  await expect(transcript.getByRole('table').getByRole('columnheader')).toHaveText([
    '标的',
    '状态',
  ]);
  await expect(transcript.getByText('合成图像')).toBeAttached();
  await expect(transcript.getByRole('img')).toHaveCount(0);
  await page.getByRole('button', { name: '加载更早的消息' }).click();
  await expect(transcript.getByText('较早的合成提问')).toBeAttached();
  await expect(transcript.getByText('已保存的桌面回复')).toBeAttached();
  await page.setViewportSize({ ...desktopViewport, width: 1280 });
  const standardWidth = await conversationWidth();
  await widthSelect.click();
  await page.getByRole('option', { name: '铺满', exact: true }).click();
  await expect.poll(conversationWidth).toBeGreaterThan(standardWidth + 40);
  await widthSelect.click();
  await page.getByRole('option', { name: '窄', exact: true }).click();
  await expect.poll(conversationWidth).toBeLessThan(standardWidth - 40);
  await page.setViewportSize({ width: 320, height: 844 });
  await expect(composer).toBeInViewport({ ratio: 1 });
  await expect(input).toHaveCSS('font-size', '16px');
  await expect(messageText).toHaveCSS('font-size', '14px');
  await expect(messageText).toHaveCSS('line-height', '23.1px');
  const actions = page.getByRole('group', { name: '会话操作' });
  const refresh = actions.getByRole('button', { name: '刷新消息' });
  const openApp = actions.getByRole('link', { name: '在 Codex App 中打开' });
  await expect(openApp).toHaveAttribute('href', `codex://threads/${existing}`);
  await expect(openApp).toHaveClass(/semi-button-light/);
  await expect(openApp).toHaveCSS('border-top-width', '1px');
  await expect(openApp).toHaveCSS('width', '32px');
  await expect(openApp).toHaveCSS('height', '32px');
  await expect
    .poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    .toBe(true);
  expect(
    await transcript.locator('pre').evaluate((block) => block.scrollWidth > block.clientWidth),
  ).toBe(true);
  const refreshHint = page.getByRole('tooltip').filter({ hasText: '刷新消息' });
  const openAppHint = page.getByRole('tooltip').filter({ hasText: '在 Codex App 中打开' });
  await expect(refreshHint).toBeHidden();
  await refresh.hover();
  await expect(refreshHint).toBeVisible();
  await page.mouse.move(0, 0);
  await expect(refreshHint).toBeHidden();
  await refresh.focus();
  await page.keyboard.press('Tab');
  await expect(openApp).toBeFocused();
  await expect(openAppHint).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(openAppHint).toBeHidden();
  existingMessages.push({ id: 'refreshed', role: 'assistant', text: '刷新后的桌面回复' });
  await refresh.click();
  await expect(page.getByText('刷新后的桌面回复')).toBeVisible();
  await page.setViewportSize(desktopViewport);
  await input.fill('合成追问');
  await widthSelect.click();
  await page.getByRole('option', { name: '铺满', exact: true }).click();
  await expect(input).toHaveValue('合成追问');
  await input.dispatchEvent('keydown', { key: 'Enter', isComposing: true });
  await input.dispatchEvent('keydown', { key: 'Enter', keyCode: 229 });
  await input.press('Shift+Enter');
  await expect(input).toHaveValue('合成追问\n');
  await input.press('Enter');
  await expect(page.getByText('网页回复 1')).toBeVisible();
  await expect(input).toHaveValue('');
  const breadcrumbs = page.getByRole('navigation', { name: '面包屑' });
  await expect(breadcrumbs.locator('[aria-current="page"]')).toHaveText('已有项目会话');
  await breadcrumbs.getByRole('link', { name: 'Codex 对话', exact: true }).press('Enter');
  await expect(page).toHaveURL(/\/chat$/);
  const create = page.getByRole('link', { name: '新建对话', exact: true });
  await create.focus();
  const createHint = page.getByRole('tooltip').filter({ hasText: '新建对话' });
  await expect(createHint).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(createHint).toBeHidden();
  await create.press('Enter');
  await expect(page).toHaveURL(/\/chat\/conversations$/);
  await expect(breadcrumbs.locator('[aria-current="page"]')).toHaveText('新建对话');
  expect(sent).toHaveLength(1);
  await input.fill('合成首条消息');
  await page.getByRole('button', { name: '发送', exact: true }).click();
  await expect(page).toHaveURL(new RegExp(`/chat/conversations/${created}$`));
  await expect(page.getByText('网页回复 2')).toBeVisible();
  await page.reload();
  await expect(page.getByText('网页回复 2')).toBeVisible();
  expect(sent).toEqual([
    { message: '合成追问', conversation_id: existing },
    { message: '合成首条消息' },
  ]);
  expect((await request.put('/api/v1/agent/connection', { data: { harness: null } })).ok()).toBe(
    true,
  );
});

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
