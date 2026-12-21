import { expect, test } from '@playwright/test';
import { mockConnection } from '../fixtures/agent-connection';
import {
  type TaskRequest,
  threadId,
  taskId,
  followUpTaskId,
  taskRoute,
  completed,
  running,
  snapshotPath,
  eventsPath,
  stateLine,
} from '../fixtures/agent-tasks';
import { deferred } from '../fixtures/deferred';

for (const historyState of ['delayed', 'failed'] as const) {
  test(`任务已绑定时历史 ${historyState} 的追问仍使用原生 ID`, async ({ page }) => {
    await mockConnection(page, 'tasks');
    await page.route(`**/api/v1/agent/tasks/${taskId}`, (route) =>
      route.fulfill({ json: completed }),
    );
    await page.route('**/api/v1/agent/tasks?*', (route) =>
      route.fulfill({ json: { tasks: [], next_cursor: null } }),
    );

    const { promise: historyGate, release: finishHistory } = deferred();
    let historyRequested = false;
    await page.route(`**/api/v1/agent/conversations/${threadId}`, async (route) => {
      historyRequested = true;
      if (historyState === 'delayed') await historyGate;
      await route.fulfill({
        status: 503,
        json: { code: 'SYNTHETIC_HISTORY_UNAVAILABLE', message: '合成历史不可用' },
      });
    });

    const submissions: TaskRequest[] = [];
    await page.route('**/api/v1/agent/tasks', (route) => {
      submissions.push(route.request().postDataJSON());
      return route.fulfill({
        status: 202,
        json: { ...completed, task_id: followUpTaskId, conversation_id: threadId },
      });
    });

    try {
      await page.goto(`${taskRoute}?task=${taskId}`);
      await expect.poll(() => historyRequested).toBe(true);
      if (historyState === 'failed') await expect(page.getByText('合成历史不可用')).toBeVisible();

      await page.getByRole('textbox', { name: '消息' }).fill('合成追问');
      await page.getByRole('button', { name: '发送', exact: true }).click();

      await expect.poll(() => submissions.length).toBe(1);
      expect(submissions[0]).toMatchObject({ message: '合成追问', conversation_id: threadId });
    } finally {
      finishHistory();
    }
  });
}

test('聊天任务结束后自动回读当前会话，返回列表时显示更新后的标题', async ({ page }) => {
  await mockConnection(page, 'tasks');
  let finished = false;
  const summary = () => ({
    id: threadId,
    title: finished ? '已更新会话' : '原会话',
    updated_at: completed.updated_at,
  });
  await page.route('**/api/v1/agent/conversations', (route) =>
    route.fulfill({ json: { conversations: [summary()], next_cursor: null } }),
  );
  await page.route('**/api/v1/agent/conversations/' + threadId, (route) =>
    route.fulfill({
      json: {
        conversation: summary(),
        messages: [
          { id: 'reply', role: 'assistant', text: finished ? '持久化新回复' : '历史回复' },
        ],
        next_cursor: null,
      },
    }),
  );
  await page.route('**/api/v1/agent/tasks?*', (route) =>
    route.fulfill({ json: { tasks: [], next_cursor: null } }),
  );
  const submissions: TaskRequest[] = [];
  await page.route('**/api/v1/agent/tasks', (route) => {
    submissions.push(route.request().postDataJSON());
    return route.fulfill({ status: 202, json: { ...running, conversation_id: threadId } });
  });
  await page.route(eventsPath, (route) => {
    finished = true;
    return route.fulfill({
      contentType: 'application/jsonl',
      body: stateLine({ ...completed, last_seq: 2 }),
    });
  });

  await page.goto('/chat');
  await page.getByRole('link', { name: '原会话', exact: true }).click();
  await expect(page.getByText('历史回复')).toBeVisible();
  await page.getByRole('textbox', { name: '消息' }).fill('合成追问');
  await page.getByRole('button', { name: '发送', exact: true }).click();
  await expect(page.getByText('持久化新回复')).toBeVisible();
  await page
    .getByRole('navigation', { name: '面包屑' })
    .getByRole('link', { name: 'Codex 对话' })
    .click();
  await expect(page.getByRole('link', { name: '已更新会话', exact: true })).toBeVisible();
  expect(submissions.map((input) => input.conversation_id)).toEqual([threadId]);
});

test('恢复任务完成时历史首读仍在途，旧响应不会成为最终会话', async ({ page }) => {
  await mockConnection(page, 'tasks');
  const conversation = { id: threadId, title: '历史首读测试', updated_at: completed.updated_at };
  let reads = 0;
  const { promise: old, release: finishOld } = deferred();
  const { promise: first, release: started } = deferred();
  await page.route('**/api/v1/agent/conversations/' + threadId, async (route) => {
    const stale = ++reads === 1;
    if (stale) {
      started();
      await old;
    }
    await route.fulfill({
      json: {
        conversation,
        next_cursor: null,
        messages: [{ id: 'answer', role: 'assistant', text: stale ? '过期内容' : '最新持久回复' }],
      },
    });
  });
  await page.route(snapshotPath, (route) =>
    route.fulfill({ json: { ...running, conversation_id: threadId } }),
  );
  await page.route(eventsPath, async (route) => {
    await first;
    await route.fulfill({
      contentType: 'application/jsonl',
      body: stateLine({ ...completed, last_seq: 2 }),
    });
  });
  try {
    await page.goto(taskRoute + '/' + threadId + '?task=' + taskId);
    await expect(page.getByText('最新持久回复')).toBeVisible();
  } finally {
    finishOld();
  }
  await expect(page.getByText('过期内容')).toHaveCount(0);
  expect(reads).toBe(2);
});
