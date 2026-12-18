import { expect, test, type Page } from '@playwright/test';
import type { components } from '@/types/api.generated';

const threadId = '00000000-0000-7000-8000-000000000029';
const thread = { id: threadId, title: '合成历史会话', updated_at: '2026-11-24T00:00:00Z' };
const threadPath = '/chat/conversations/' + threadId;
const streamPath = '**/api/v1/agent/messages/stream';
const scope = 'a'.repeat(64);

async function mockConnection(page: Page, tasks = false) {
  await page.route('**/api/v1/agent/connection', (route) =>
    route.fulfill({
      json: {
        harness: 'codex',
        project_directory: '/synthetic/project',
        task_scope_id: tasks ? scope : null,
        task_submission_enabled: tasks,
      },
    }),
  );
}

test('宽度偏好存储受限时使用默认值，允许在本页调整宽度', async ({ page }) => {
  await mockConnection(page);
  await page.addInitScript(() => {
    for (const name of ['getItem', 'setItem'] as const) {
      const original = Storage.prototype[name];
      Object.defineProperty(Storage.prototype, name, {
        value(this: Storage, key: string, ...args: string[]) {
          if (key === 'trendfolio.conversation-width')
            throw new DOMException('禁止访问', 'SecurityError');
          return Reflect.apply(original, this, [key, ...args]);
        },
      });
    }
  });
  await page.goto('/chat/conversations');
  const width = page.getByRole('combobox', { name: '对话宽度' });
  await expect(width).toHaveText('标准');
  await width.click();
  await page.getByRole('option', { name: '窄', exact: true }).click();
  await expect(width).toHaveText('窄');
});

test('旧版发送失败保留草稿，重试成功再清空', async ({ page }) => {
  await mockConnection(page);
  const sent: unknown[] = [];
  await page.route('**/api/v1/agent/conversations/' + threadId, (route) =>
    route.fulfill({ json: { conversation: thread, messages: [], next_cursor: null } }),
  );
  await page.route(streamPath, (route) => {
    sent.push(route.request().postDataJSON());
    if (sent.length === 1) return route.fulfill({ status: 503, json: { message: '合成发送失败' } });
    return route.fulfill({
      contentType: 'application/jsonl',
      body: JSON.stringify({ type: 'completed', conversation_id: threadId }) + '\n',
    });
  });
  await page.goto(threadPath);
  const editor = page.getByRole('textbox', { name: '消息' });
  await editor.fill('合成草稿');
  const send = page.getByRole('button', { name: '发送', exact: true });
  await send.click();
  await expect(page.getByText('合成发送失败')).toBeVisible();
  await expect(editor).toHaveValue('合成草稿');
  await send.click();
  await expect(editor).toHaveValue('');
  await expect(page.getByText('合成发送失败')).toHaveCount(0);
  expect(sent).toEqual(Array(2).fill({ message: '合成草稿', conversation_id: threadId }));
});

test('新建页离开后旧版请求继续完成，不跳转、不改动当前会话草稿和消息', async ({ page }) => {
  await mockConnection(page);
  await page.route('**/api/v1/agent/conversations', (route) =>
    route.fulfill({ json: { conversations: [thread], next_cursor: null } }),
  );
  await page.route('**/api/v1/agent/conversations/' + threadId, (route) =>
    route.fulfill({
      json: {
        conversation: thread,
        messages: [{ id: 'saved', role: 'user', text: '当前问题' }],
        next_cursor: null,
      },
    }),
  );
  let finish = () => {};
  const gate = new Promise<void>((resolve) => {
    finish = resolve;
  });
  const lateId = '00000000-0000-7000-8000-000000000030';
  await page.route(streamPath, async (route) => {
    await gate;
    return route.fulfill({
      contentType: 'application/jsonl',
      body: [
        { type: 'message', message: { id: 'late', role: 'assistant', text: '上一会话晚到回复' } },
        { type: 'completed', conversation_id: lateId },
      ]
        .map((event) => JSON.stringify(event) + '\n')
        .join(''),
    });
  });
  await page.goto('/chat/conversations');
  const editor = page.getByRole('textbox', { name: '消息' });
  const response = page.waitForResponse(streamPath);
  try {
    await editor.fill('旧页面提交');
    await editor.press('Enter');
    await expect(page.getByText('Codex 正在回复')).toBeVisible();
    await page
      .getByRole('navigation', { name: '面包屑' })
      .getByRole('link', { name: 'Codex 对话' })
      .click();
    await page.getByRole('link', { name: thread.title, exact: true }).click();
    await expect(page.getByText('当前问题')).toBeVisible();
    await editor.fill('要保留的新草稿');
  } finally {
    finish();
  }
  await (await response).finished();
  // 等页面完成一次用户操作，确保已处理旧请求返回的完成事件。
  await page.getByRole('button', { name: '刷新消息' }).click();
  await expect(page).toHaveURL(threadPath);
  await expect(editor).toHaveValue('要保留的新草稿');
  await expect(page.getByText('上一会话晚到回复')).toHaveCount(0);
});

test('任务恢复时加载更早的消息，历史优先于同 ID 预览，任务结束后回读最终版本', async ({ page }) => {
  await mockConnection(page, true);
  const task: components['schemas']['AgentTaskSnapshot'] = {
    task_id: '11111111-1111-4111-8111-111111111111',
    task_scope_id: scope,
    conversation_id: threadId,
    status: 'running',
    created_at: thread.updated_at,
    updated_at: thread.updated_at,
    error_code: null,
    error_message: null,
    cancel_requested: false,
    last_seq: 1,
  };
  const question = { id: 'question', role: 'user', text: '最新问题' };
  const preview = { id: 'reply', role: 'assistant', text: '生成中' };
  let complete = false;
  await page.route('**/api/v1/agent/conversations/' + threadId + '*', (route) => {
    const older = new URL(route.request().url()).searchParams.get('cursor') === 'older';
    return route.fulfill({
      json: {
        conversation: thread,
        messages: older
          ? [
              { id: 'previous', role: 'assistant', text: '更早的回复' },
              { ...question, text: '分页旧副本' },
            ]
          : complete
            ? [question, { ...preview, text: '最终回复' }]
            : [question],
        next_cursor: older ? null : 'older',
      },
    });
  });
  let release = () => {};
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
  const path = '**/api/v1/agent/tasks/' + task.task_id;
  let first = true;
  await page.route(path, async (route) => {
    if (first) {
      first = false;
      return route.fulfill({ json: task });
    }
    await gate;
    return route.fulfill({ json: { ...task, status: 'succeeded', last_seq: 2 } });
  });
  await page.route(path + '/events?*', (route) =>
    route.fulfill({
      contentType: 'application/jsonl',
      body:
        JSON.stringify({
          type: 'preview',
          version: 1,
          messages: [{ ...question, text: '问题预览' }, preview],
        }) + '\n',
    }),
  );
  const messages = page.getByRole('log', { name: '消息' }).locator('p');
  try {
    await page.goto(threadPath + '?task=' + task.task_id);
    await expect(messages).toHaveText(['最新问题', '生成中']);
    await expect(page.getByRole('button', { name: '刷新消息' })).toBeDisabled();
    await page.getByRole('button', { name: '加载更早的消息' }).click();
    await expect(messages).toHaveText(['更早的回复', '最新问题', '生成中']);
  } finally {
    complete = true;
    release();
  }
  await expect(messages).toHaveText(['更早的回复', '最新问题', '最终回复']);
  await expect(page.getByRole('button', { name: '刷新消息' })).toBeEnabled();
});

test('旧版停止时已在途的完成事件不会清空草稿或打开新会话', async ({ page }) => {
  await mockConnection(page);
  await page.addInitScript((id) => {
    const original = window.fetch.bind(window);
    window.fetch = (resource, init) => {
      if (resource !== '/api/v1/agent/messages/stream') return original(resource, init);
      const encoder = new TextEncoder();
      // 模拟取消与最后一批事件同时到达，读取器仍可读到缓冲区中的帧。
      const body = new ReadableStream({
        start(controller) {
          init?.signal?.addEventListener(
            'abort',
            () => {
              const frames = [
                { type: 'delta', message_id: 'late', text: '取消后的增量' },
                { type: 'completed', conversation_id: id },
              ];
              controller.enqueue(
                encoder.encode(frames.map((event) => JSON.stringify(event) + '\n').join('')),
              );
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
  }, threadId);
  await page.goto('/chat/conversations');
  const editor = page.getByRole('textbox', { name: '消息' });
  await editor.fill('待停止的草稿');
  await editor.press('Enter');
  await page.getByRole('button', { name: '停止', exact: true }).click();
  await expect(page.getByRole('button', { name: '发送', exact: true })).toBeEnabled();
  await expect(page).toHaveURL('/chat/conversations');
  await expect(editor).toHaveValue('待停止的草稿');
  await expect(page.getByText('取消后的增量')).toHaveCount(0);
});
