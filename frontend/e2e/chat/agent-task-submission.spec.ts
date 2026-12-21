import { expect, test } from '@playwright/test';
import { mockEmptyConversation } from '../fixtures/agent-conversations';
import { mockConnection, scope } from '../fixtures/agent-connection';
import {
  type TaskRequest,
  threadId,
  taskId,
  taskRoute,
  receiptKey,
  completed,
} from '../fixtures/agent-tasks';

test('原提交回执丢失且重试被拒绝后仍可按原标识恢复', async ({ page }) => {
  await mockConnection(page, 'tasks');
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

test('首次提交明确被拒但浏览器无法删除回执时，保留草稿并禁止重试原提交', async ({ page }) => {
  await mockConnection(page, 'tasks');
  await page.addInitScript((key) => {
    const remove = Storage.prototype.removeItem;
    Storage.prototype.removeItem = function (name: string) {
      if (name === key) throw new Error('合成存储异常');
      remove.call(this, name);
    };
  }, receiptKey);
  await page.route('**/api/v1/agent/tasks', (route) =>
    route.fulfill({ status: 422, json: { code: 'VALIDATION_ERROR', message: '合成拒绝' } }),
  );
  await page.goto(taskRoute);
  const editor = page.getByRole('textbox', { name: '消息' });
  await editor.fill('合成草稿');
  await page.getByRole('button', { name: '发送', exact: true }).click();
  await expect(page.getByText(/合成拒绝.*浏览器无法清除本次回执/)).toBeVisible();
  await expect(editor).toHaveValue('合成草稿');
  await expect(page.getByRole('button', { name: '重试原提交' })).toHaveCount(0);
});

for (const recovery of ['重试原提交', '再次查找'] as const) {
  for (const edit of [false, true]) {
    test(`${recovery}确认同一提交后${edit ? '保留修改后的草稿' : '清空原草稿'}`, async ({
      page,
    }) => {
      await mockConnection(page, 'tasks');
      const posts: TaskRequest[] = [];
      let lookups = 0;
      await page.route('**/api/v1/agent/tasks', (route) => {
        posts.push(route.request().postDataJSON());
        return posts.length === 1 ? route.abort('failed') : route.fulfill({ json: completed });
      });
      await page.route('**/api/v1/agent/tasks?*', (route) =>
        route.fulfill({ json: { tasks: ++lookups === 1 ? [] : [completed], next_cursor: null } }),
      );
      await mockEmptyConversation(page, {
        id: threadId,
        title: '已确认会话',
        updated_at: completed.updated_at,
      });
      await page.goto(taskRoute);
      const input = page.getByRole('textbox', { name: '消息' });
      await input.fill('待确认问题');
      await page.getByRole('button', { name: '发送', exact: true }).click();
      const action = page.getByRole('button', { name: recovery, exact: true });
      await expect(action).toBeVisible();
      await expect(input).toHaveValue('待确认问题');
      if (edit) await input.fill('保留的新问题');
      await action.click();
      await expect(page.getByRole('heading', { name: '已确认会话' })).toBeAttached();
      await expect(input).toHaveValue(edit ? '保留的新问题' : '');
      expect(posts).toHaveLength(recovery === '重试原提交' ? 2 : 1);
      if (posts.length === 2) expect(posts[1]).toEqual(posts[0]);
      expect(lookups).toBe(recovery === '再次查找' ? 2 : 1);
    });
  }
}

test('超过原提交重试期限后保留回查入口，不重新提交', async ({ page }) => {
  await mockConnection(page, 'tasks');
  await page.clock.install();
  let posts = 0;
  await page.route('**/api/v1/agent/tasks', (route) => {
    posts++;
    return route.abort();
  });
  await page.route('**/api/v1/agent/tasks?*', (route) =>
    route.fulfill({ json: { tasks: [], next_cursor: null } }),
  );
  await page.goto(taskRoute);
  await page.getByRole('textbox', { name: '消息' }).fill('合成过期任务');
  await page.getByRole('button', { name: '发送', exact: true }).click();
  const retry = page.getByRole('button', { name: '重试原提交' });
  await expect(retry).toBeVisible();
  // Playwright 单次快进按 32 位有符号毫秒数处理。
  await page.clock.fastForward(20 * 86400000);
  await page.clock.fastForward(5 * 86400000);
  await expect(retry).toBeVisible();
  await page.clock.fastForward(5 * 86400000);
  await expect(retry).toHaveCount(0);
  await expect(page.getByRole('button', { name: '再次查找' })).toBeVisible();
  expect(posts).toBe(1);
});
