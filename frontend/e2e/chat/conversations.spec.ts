import { expect, test } from '@playwright/test';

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
  const messageTable = transcript.getByRole('region', { name: '消息表格' });
  await expect(messageTable).toHaveAttribute('tabindex', '0');
  await expect(messageTable.getByRole('table').getByRole('columnheader')).toHaveText([
    '标的',
    '状态',
  ]);
  await expect(transcript.getByText('合成图像')).toBeAttached();
  await expect(messageTable.getByRole('cell').first()).toHaveCSS('padding-block-start', '7px');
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

test('窄屏长会话标题随表格滚动，时间和操作链接不被遮挡', async ({ page }) => {
  const id = '11111111-1111-4111-8111-111111111111';
  const title = '这是用于验证列宽的很长的测试会话标题'.repeat(3);
  await page.route('**/api/v1/agent/conversations', (route) =>
    route.fulfill({
      json: {
        conversations: [{ id, title, updated_at: '2026-12-13T01:02:03Z' }],
        next_cursor: null,
      },
    }),
  );
  await page.goto('/chat');
  const region = page.getByRole('region', { name: '项目会话' });
  const action = region.getByRole('link', { name: '在 Codex App 中打开 ' + title });
  for (const width of [320, 390]) {
    await page.setViewportSize({ width, height: 844 });
    await expect(region.getByRole('rowheader')).toHaveAttribute('scope', 'row');
    await region.focus();
    await page.keyboard.press('Tab');
    await expect(region.getByRole('link', { name: title, exact: true })).toBeFocused();
    await page.keyboard.press('Tab');
    await expect(action).toBeFocused();
    await region.evaluate((el) => {
      el.scrollLeft = el.scrollWidth;
    });
    for (const cell of [region.getByRole('cell').first(), action]) {
      expect(
        await cell.evaluate((el) => {
          const r = el.getBoundingClientRect();
          return [0.1, 0.5, 0.9].every((t) =>
            el.contains(document.elementFromPoint(r.left + r.width * t, r.top + r.height / 2)),
          );
        }),
      ).toBe(true);
    }
  }
});

test('不同消息中的同名 Markdown 脚注指向各自的内容', async ({ page }) => {
  const id = '00000000-0000-7000-8000-000000000018';
  await page.route('**/api/v1/agent/connection', (route) =>
    route.fulfill({ json: { harness: 'codex', project_directory: '/synthetic/project' } }),
  );
  await page.route('**/api/v1/agent/conversations/' + id, (route) =>
    route.fulfill({
      json: {
        conversation: { id, title: '脚注测试', updated_at: '2026-11-23T08:00:00Z' },
        messages: ['甲', '乙'].map((label) => ({
          id: label,
          role: 'assistant',
          text: label + '的引用[^1]\n\n[^1]: ' + label + '的说明',
        })),
        next_cursor: null,
      },
    }),
  );
  await page.goto('/chat/conversations/' + id);
  const refs = page.getByRole('log', { name: '消息' }).locator('sup a');
  await expect(refs).toHaveCount(2);
  const targets = await refs.evaluateAll((links) =>
    links.map(
      (link) => document.getElementById(link.getAttribute('href')?.slice(1) ?? '')?.textContent,
    ),
  );
  expect(targets).toEqual([
    expect.stringContaining('甲的说明'),
    expect.stringContaining('乙的说明'),
  ]);
});
