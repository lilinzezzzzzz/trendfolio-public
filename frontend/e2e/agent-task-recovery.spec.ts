import { expect, test, type Page } from '@playwright/test';

import type { components } from '../src/types/api.generated';

type Task = components['schemas']['AgentTaskSnapshot'];
type TaskRequest = components['schemas']['AgentTaskSubmission'];

const scope = 'a'.repeat(64);
const threadId = '11111111-1111-4111-8111-111111111111';
const taskId = '22222222-2222-4222-8222-222222222222';
const followUpTaskId = '33333333-3333-4333-8333-333333333333';
const taskRoute = '/chat/conversations';
const receiptKey = 'trendfolio.agent-task.new';

const completed: Task = {
  task_id: taskId,
  task_scope_id: scope,
  conversation_id: threadId,
  status: 'succeeded',
  created_at: '2026-12-06T08:00:00Z',
  updated_at: '2026-12-06T08:00:01Z',
  last_seq: 3,
  cancel_requested: false,
  error_code: null,
  error_message: null,
};

async function mockConnection(page: Page) {
  await page.route('**/api/v1/agent/connection', (route) =>
    route.fulfill({
      json: {
        harness: 'codex',
        project_directory: '/synthetic/project',
        task_scope_id: scope,
        task_submission_enabled: true,
      },
    }),
  );
}

for (const historyState of ['delayed', 'failed'] as const) {
  test(`任务已绑定时历史 ${historyState} 的追问仍使用原生 ID`, async ({ page }) => {
    await mockConnection(page);
    await page.route(`**/api/v1/agent/tasks/${taskId}`, (route) =>
      route.fulfill({ json: completed }),
    );
    await page.route('**/api/v1/agent/tasks?*', (route) =>
      route.fulfill({ json: { tasks: [], next_cursor: null } }),
    );

    let finishHistory: () => void = () => {};
    const historyGate = new Promise<void>((resolve) => {
      finishHistory = resolve;
    });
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

test('原提交回执丢失且重试被拒绝后仍可按原标识恢复', async ({ page }) => {
  await mockConnection(page);
  let authorized = false;
  const submissions: TaskRequest[] = [];
  const lookups: URLSearchParams[] = [];
  await page.route('**/api/v1/agent/tasks', (route) => {
    submissions.push(route.request().postDataJSON());
    if (submissions.length === 1) return route.abort('failed');
    return route.fulfill({
      status: 401,
      json: { code: 'SYNTHETIC_UNAUTHORIZED', message: '合成认证已失效' },
    });
  });
  await page.route('**/api/v1/agent/tasks?*', (route) => {
    lookups.push(new URL(route.request().url()).searchParams);
    return route.fulfill({ json: { tasks: authorized ? [completed] : [], next_cursor: null } });
  });
  await page.route(`**/api/v1/agent/conversations/${threadId}`, (route) =>
    route.fulfill({
      json: {
        conversation: { id: threadId, title: '已恢复的原生会话', updated_at: completed.updated_at },
        messages: [],
        next_cursor: null,
        last_turn_status: 'completed',
      },
    }),
  );

  await page.goto(taskRoute);
  await page.getByRole('textbox', { name: '消息' }).fill('合成原提交');
  await page.getByRole('button', { name: '发送', exact: true }).click();
  const retry = page.getByRole('button', { name: '重试原提交' });
  await expect(retry).toBeVisible();
  await retry.click();
  await expect(page.getByText('合成认证已失效', { exact: true })).toBeVisible();
  expect(submissions).toHaveLength(2);
  expect(submissions[1]).toEqual(submissions[0]);

  const originalRequestId = submissions[0]?.client_request_id;
  expect(originalRequestId).toBeDefined();
  await expect
    .poll(() => page.evaluate((key) => sessionStorage.getItem(key), receiptKey))
    .toBe(JSON.stringify({ task_scope_id: scope, client_request_id: originalRequestId }));

  authorized = true;
  await page.reload();
  await expect(page).toHaveURL(new RegExp(`task=${taskId}$`));
  await expect(page.getByRole('heading', { name: '已恢复的原生会话' })).toBeAttached();
  expect(lookups.length).toBeGreaterThanOrEqual(2);
  for (const lookup of lookups) {
    expect(lookup.get('task_scope_id')).toBe(scope);
    expect(lookup.get('client_request_id')).toBe(originalRequestId);
  }
  expect(submissions).toHaveLength(2);
});
