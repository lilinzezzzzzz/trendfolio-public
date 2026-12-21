import { expect, test } from '@playwright/test';
import { mockEmptyConversation } from '../fixtures/agent-conversations';
import { mockConnection, scope } from '../fixtures/agent-connection';
import {
  installReceipt,
  threadId,
  taskId,
  followUpTaskId,
  taskRoute,
  receiptKey,
  completed,
  running,
  taskUrl,
  snapshotPath,
} from '../fixtures/agent-tasks';

test('项目对话不回查其他范围的回执，清除时保留标的研究回执', async ({ page }) => {
  await mockConnection(page, 'tasks');
  const researchKey = 'trendfolio.agent-task.target.515880';
  const receipt = JSON.stringify({
    task_scope_id: 'b'.repeat(64),
    client_request_id: followUpTaskId,
  });
  await page.addInitScript(
    ({ receiptKey, researchKey, receipt }) => {
      sessionStorage.setItem(receiptKey, receipt);
      sessionStorage.setItem(researchKey, receipt);
    },
    { receiptKey, researchKey, receipt },
  );
  const requests: string[] = [];
  await page.route('**/api/v1/agent/tasks**', (route) => {
    requests.push(route.request().url());
    return route.abort();
  });
  await page.goto(taskUrl);
  await expect(page.getByText('当前 Codex 账号或工作区无法读取原提交')).toBeVisible();
  await expect(page.getByRole('button', { name: /再次查找|重试原提交/ })).toHaveCount(0);
  await page.getByRole('button', { name: '清除本页回执' }).click();
  await expect(page).toHaveURL(new RegExp(taskRoute + '$'));
  expect(await page.evaluate((key) => sessionStorage.getItem(key), receiptKey)).toBeNull();
  expect(await page.evaluate((key) => sessionStorage.getItem(key), researchKey)).toBe(receipt);
  expect(requests).toEqual([]);
});

for (const source of ['URL', '回执'] as const) {
  test(`已有会话拒绝来自${source}的其他会话任务，不显示预览或取消入口`, async ({ page }) => {
    await mockConnection(page, 'tasks');
    const foreign = { ...running, conversation_id: followUpTaskId };
    const calls: string[] = [];
    if (source === '回执')
      await installReceipt(page, 'trendfolio.agent-task.' + threadId, {
        task_scope_id: scope,
        client_request_id: taskId,
      });
    await mockEmptyConversation(page, {
      id: threadId,
      title: '合成会话A',
      updated_at: completed.updated_at,
    });
    await page.route('**/api/v1/agent/tasks**', (route) => {
      const url = new URL(route.request().url());
      calls.push(url.pathname);
      if (url.pathname.endsWith('/events'))
        return route.fulfill({
          contentType: 'application/jsonl',
          body:
            JSON.stringify({
              type: 'preview',
              version: 1,
              messages: [{ role: 'assistant', id: 'other', text: '会话B预览' }],
            }) + '\n',
        });
      if (url.pathname.endsWith('/cancel')) return route.abort();
      return route.fulfill({
        json: url.search ? { tasks: [foreign], next_cursor: null } : foreign,
      });
    });
    await page.goto(taskRoute + '/' + threadId + (source === 'URL' ? '?task=' + taskId : ''));
    await expect(page.getByText('任务快照无效或与当前任务不符。')).toBeVisible();
    await expect(page.getByText('会话B预览')).toHaveCount(0);
    await expect(page.getByRole('button', { name: '停止', exact: true })).toHaveCount(0);
    expect(calls).toEqual([
      source === 'URL' ? '/api/v1/agent/tasks/' + taskId : '/api/v1/agent/tasks',
    ]);
  });
}

test('原生会话按回执优先恢复自己的任务，保留匹配的取消目标', async ({ page }) => {
  await mockConnection(page, 'tasks');
  await installReceipt(page, 'trendfolio.agent-task.' + threadId, {
    task_scope_id: scope,
    client_request_id: taskId,
  });
  await mockEmptyConversation(page, {
    id: threadId,
    title: '合成会话A',
    updated_at: completed.updated_at,
  });
  const current = { ...running, conversation_id: threadId };
  const cancelledIds: string[] = [];
  const other: string[] = [];
  await page.route('**/api/v1/agent/tasks**', (route) => {
    const url = new URL(route.request().url());
    if (url.pathname.includes(followUpTaskId)) other.push(url.pathname);
    if (url.pathname.endsWith('/cancel')) {
      cancelledIds.push(url.pathname);
      return route.fulfill({ json: { ...current, status: 'cancelled', last_seq: 2 } });
    }
    if (url.pathname.endsWith('/events'))
      return route.fulfill({ contentType: 'application/jsonl', body: '' });
    return route.fulfill({
      json: url.pathname.endsWith('/tasks') ? { tasks: [current], next_cursor: null } : current,
    });
  });
  await page.goto(taskRoute + '/' + threadId + '?task=' + followUpTaskId);
  await page.getByRole('button', { name: '停止', exact: true }).click();
  await expect(page.getByText('任务已取消', { exact: true })).toBeVisible();
  expect(cancelledIds).toEqual(['/api/v1/agent/tasks/' + taskId + '/cancel']);
  expect(other).toEqual([]);
});

test('新建页追问提交结果未知时，自动和手动回查均拒绝其他原生会话', async ({ page }) => {
  await mockConnection(page, 'tasks');
  await page.route(snapshotPath, (route) => route.fulfill({ json: completed }));
  await mockEmptyConversation(page, {
    id: threadId,
    title: '原生会话A',
    updated_at: completed.updated_at,
  });
  const foreign = { ...running, task_id: followUpTaskId, conversation_id: followUpTaskId };
  let lookups = 0;
  let submissions = 0;
  const unexpected: string[] = [];
  await page.route('**/api/v1/agent/tasks/' + followUpTaskId + '**', (route) => {
    unexpected.push(route.request().url());
    return route.abort();
  });
  await page.route('**/api/v1/agent/tasks', (route) => {
    submissions++;
    return route.abort('failed');
  });
  await page.route('**/api/v1/agent/tasks?*', (route) => {
    lookups++;
    return route.fulfill({ json: { tasks: [foreign], next_cursor: null } });
  });
  await page.goto(taskUrl);
  await expect(page.getByRole('heading', { name: '原生会话A' })).toBeAttached();
  await page.getByRole('textbox', { name: '消息' }).fill('合成追问');
  await page.getByRole('button', { name: '发送', exact: true }).click();
  const error = page.getByText('任务快照无效或与当前任务不符。');
  await expect(error).toBeVisible();
  await page.getByRole('button', { name: '再次查找' }).click();
  await expect.poll(() => lookups).toBe(2);
  await expect(error).toBeVisible();
  expect(submissions).toBe(1);
  expect(unexpected).toEqual([]);
});

test('提交时服务端确认范围变化，刷新连接并保留回执，不向旧范围回查', async ({ page }) => {
  let changed = false;
  await page.route('**/api/v1/agent/connection', (route) =>
    route.fulfill({
      json: {
        harness: 'codex',
        task_scope_id: changed ? 'b'.repeat(64) : scope,
        task_submission_enabled: true,
      },
    }),
  );
  const methods: string[] = [];
  await page.route('**/api/v1/agent/tasks**', (route) => {
    methods.push(route.request().method());
    if (route.request().method() === 'GET')
      return route.fulfill({ json: { tasks: [], next_cursor: null } });
    changed = true;
    return route.fulfill({
      status: 409,
      json: { code: 'AGENT_TASK_SCOPE_CHANGED', message: '合成范围变化' },
    });
  });
  await page.goto(taskRoute);
  await page.getByRole('textbox', { name: '消息' }).fill('合成任务');
  await page.getByRole('button', { name: '发送', exact: true }).click();
  await expect(page.getByText('当前 Codex 账号或工作区无法读取原提交')).toBeVisible();
  await expect(page.getByRole('button', { name: /再次查找|重试原提交/ })).toHaveCount(0);
  expect(methods).toEqual(['POST']);
  const box = page.getByRole('textbox', { name: '消息' });
  await expect(box).toHaveValue('');
  await box.fill('另一个范围的草稿');
  changed = false;
  await page.evaluate(() => window.dispatchEvent(new Event('visibilitychange')));
  await expect(box).toHaveValue('合成任务');
  await expect(page.getByRole('button', { name: '再次查找' })).toBeVisible();
  expect(methods).toEqual(['POST', 'GET']);
});

test('提交遇到范围冲突，连接核验失败后保留原草稿和回执，原范围恢复才可重试', async ({ page }) => {
  let failed = false;
  await page.route('**/api/v1/agent/connection', (route) =>
    failed
      ? route.fulfill({ status: 403, json: { message: '合成连接核验失败' } })
      : route.fulfill({
          json: { harness: 'codex', task_scope_id: scope, task_submission_enabled: true },
        }),
  );
  const posts: unknown[] = [];
  const reads: string[] = [];
  await page.route('**/api/v1/agent/tasks**', (route) => {
    if (route.request().method() !== 'POST') {
      reads.push(route.request().url());
      return route.abort();
    }
    posts.push(route.request().postDataJSON());
    failed = true;
    return route.fulfill({
      status: 409,
      json: { code: 'AGENT_TASK_SCOPE_CHANGED', message: '模拟范围变更' },
    });
  });
  await page.goto(taskRoute);
  const draft = page.getByRole('textbox', { name: '消息' });
  await draft.fill('合成未确认草稿');
  await page.getByRole('button', { name: '发送', exact: true }).click();
  await expect(page.getByText(/合成连接核验失败/)).toBeVisible();
  await expect(draft).toHaveValue('合成未确认草稿');
  const receipt = await page.evaluate((key) => sessionStorage.getItem(key), receiptKey);
  expect(receipt).toBeTruthy();
  expect(receipt).not.toContain('合成未确认草稿');
  await expect(page.getByRole('button', { name: /再次查找|重试原提交/ })).toHaveCount(0);
  await expect(page.getByRole('button', { name: '发送', exact: true })).toBeDisabled();
  await draft.fill('核验期间修改后的草稿');
  failed = false;
  await page.getByRole('button', { name: '重试', exact: true }).click();
  await expect(page.getByRole('button', { name: '重试原提交' })).toBeVisible();
  await expect(draft).toHaveValue('核验期间修改后的草稿');
  expect(await page.evaluate((key) => sessionStorage.getItem(key), receiptKey)).toEqual(receipt);
  expect(posts).toHaveLength(1);
  expect(reads).toEqual([]);
});
