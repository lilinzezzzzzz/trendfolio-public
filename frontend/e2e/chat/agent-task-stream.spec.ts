import { expect, test } from '@playwright/test';
import { mockConnection, scope } from '../fixtures/agent-connection';
import {
  installReceipt,
  taskId,
  followUpTaskId,
  taskRoute,
  receiptKey,
  running,
  cancelled,
  taskUrl,
  snapshotPath,
  eventsPath,
  stateLine,
} from '../fixtures/agent-tasks';

test('任务流格式错误后保留回执，手动重连核对快照后再恢复订阅', async ({ page }) => {
  await mockConnection(page, 'tasks');
  const receipt = { task_scope_id: scope, client_request_id: followUpTaskId };
  await installReceipt(page, receiptKey, receipt);
  let submissions = 0;
  await page.route('**/api/v1/agent/tasks', (route) => {
    submissions++;
    return route.abort();
  });
  await page.route('**/api/v1/agent/tasks?*', (route) =>
    route.fulfill({ json: { tasks: [running], next_cursor: null } }),
  );
  const cursors: string[] = [];
  await page.route(snapshotPath, (route) => {
    cursors.push('snapshot');
    return route.fulfill({ json: { ...running, last_seq: 3 } });
  });
  await page.route(eventsPath, (route) => {
    cursors.push(new URL(route.request().url()).search);
    // 手动恢复时遇到网络中断，应自动沿用同一游标重连。
    if (cursors.length === 3) return route.abort('failed');
    const events =
      cursors.length === 1
        ? [
            { type: 'state', seq: 2, task: { ...running, last_seq: 2 } },
            { type: 'preview', version: 4, messages: [null] },
          ]
        : [
            {
              type: 'state',
              seq: 4,
              task: { ...cancelled, last_seq: 4 },
            },
          ];
    return route.fulfill({
      contentType: 'application/jsonl',
      body: events.map((event) => JSON.stringify(event) + '\n').join(''),
    });
  });
  await page.goto(`${taskRoute}?task=${taskId}`);
  await expect(page.getByText('任务事件格式无效。', { exact: true })).toBeVisible();
  expect(await page.evaluate((key) => sessionStorage.getItem(key), receiptKey)).toBe(
    JSON.stringify(receipt),
  );
  await page.getByRole('button', { name: '重新连接任务' }).click();
  await expect(page.getByText('任务已取消', { exact: true })).toBeVisible();
  expect(cursors).toEqual(['?after_seq=1', 'snapshot', '?after_seq=3', '?after_seq=3']);
  expect(submissions).toBe(0);
});

test('末行中断仅重连已确认的状态游标，不需要手动操作', async ({ page }) => {
  await mockConnection(page, 'tasks');
  await page.route(snapshotPath, (route) => route.fulfill({ json: running }));
  const cursors: string[] = [];
  await page.route(eventsPath, (route) => {
    cursors.push(new URL(route.request().url()).search);
    const body =
      cursors.length === 1
        ? stateLine({ ...running, last_seq: 2 }) + '{"type":"sta'
        : stateLine(cancelled);
    return route.fulfill({ contentType: 'application/jsonl', body });
  });
  await page.goto(taskUrl);
  await expect(page.getByText('任务已取消', { exact: true })).toBeVisible();
  expect(cursors).toEqual(['?after_seq=1', '?after_seq=2']);
});

test('历史事件持续跳号时，手动回查已终止的任务，不再回放错误事件', async ({ page }) => {
  await mockConnection(page, 'tasks');
  let reads = 0;
  let streams = 0;
  await page.route(snapshotPath, (route) =>
    route.fulfill({ json: ++reads === 1 ? running : cancelled }),
  );
  await page.route(eventsPath, (route) => {
    streams++;
    return route.fulfill({ contentType: 'application/jsonl', body: stateLine(cancelled) });
  });
  await page.goto(taskUrl);
  await expect(page.getByText('任务事件序号不连续。')).toBeVisible();
  await page.getByRole('button', { name: '重新连接任务' }).click();
  await expect(page.getByText('任务已取消', { exact: true })).toBeVisible();
  expect([reads, streams]).toEqual([2, 1]);
});

test('流结束后拒绝错误任务的快照，保留原地址，手动重试仍核对身份', async ({ page }) => {
  await mockConnection(page, 'tasks');
  let reads = 0;
  const wrong = { ...running, task_id: followUpTaskId, last_seq: 2 };
  await page.route(snapshotPath, (route) =>
    route.fulfill({ json: [running, wrong, wrong, cancelled][reads++] }),
  );
  await page.route(eventsPath, (route) =>
    route.fulfill({ contentType: 'application/jsonl', body: '' }),
  );
  const foreign: string[] = [];
  await page.route(`**/api/v1/agent/tasks/${followUpTaskId}**`, (route) => {
    foreign.push(route.request().url());
    return route.abort();
  });
  await page.goto(taskUrl);
  const retry = page.getByRole('button', { name: '重新连接任务' });
  await expect(page.getByText('任务快照无效或与当前任务不符。')).toBeVisible();
  await retry.click();
  await expect.poll(() => reads).toBe(3);
  await expect(retry).toBeVisible();
  await retry.click();
  await expect(page.getByText('任务已取消', { exact: true })).toBeVisible();
  await expect(page).toHaveURL(new RegExp('task=' + taskId + '$'));
  expect(foreign).toEqual([]);
});

test('连续半行中断没有状态进展时暂停，回查快照可恢复', async ({ page }) => {
  await mockConnection(page, 'tasks');
  let reads = 0;
  let streams = 0;
  await page.route(snapshotPath, (route) =>
    route.fulfill({ json: ++reads === 1 ? running : cancelled }),
  );
  await page.route(eventsPath, (route) => {
    streams++;
    return route.fulfill({ contentType: 'application/jsonl', body: '{"type":' });
  });
  await page.goto(taskUrl);
  await expect(page.getByText(/任务流多次提前结束/)).toBeVisible();
  expect(streams).toBe(3);
  await page.getByRole('button', { name: '重新连接任务' }).click();
  await expect(page.getByText('任务已取消', { exact: true })).toBeVisible();
});

test('任务流拒绝访问时重新核验连接，不重新提交任务', async ({ page }) => {
  let reads = 0;
  await page.route('**/api/v1/agent/connection', (route) => {
    reads++;
    return route.fulfill({
      json: { harness: 'codex', task_scope_id: scope, task_submission_enabled: true },
    });
  });
  await page.route(snapshotPath, (route) => route.fulfill({ json: running }));
  await page.route(eventsPath, (route) =>
    route.fulfill({ status: 403, json: { code: 'FORBIDDEN', message: '合成权限变化' } }),
  );
  const writes: string[] = [];
  await page.route('**/api/v1/agent/tasks', (route) => {
    writes.push(route.request().method());
    return route.abort();
  });
  await page.goto(taskUrl);
  await expect(page.getByText('合成权限变化')).toBeVisible();
  await expect.poll(() => reads).toBe(2);
  expect(writes).toEqual([]);
});

test('暂停的任务流收到取消请求后仍可重连确认终态，不重复取消', async ({ page }) => {
  await mockConnection(page, 'tasks');
  let reads = 0;
  let cancellations = 0;
  await page.route(snapshotPath, (route) =>
    route.fulfill({ json: ++reads === 1 ? running : cancelled }),
  );
  await page.route(eventsPath, (route) =>
    route.fulfill({ contentType: 'application/jsonl', body: stateLine(cancelled) }),
  );
  await page.route(snapshotPath + '/cancel', (route) => {
    cancellations++;
    return route.fulfill({ json: { ...running, last_seq: 2, cancel_requested: true } });
  });
  await page.goto(taskUrl);
  const reconnect = page.getByRole('button', { name: '重新连接任务' });
  await expect(reconnect).toBeVisible();
  const stop = page.getByRole('button', { name: '停止', exact: true });
  await stop.evaluate((button) => {
    if (button instanceof HTMLButtonElement) {
      button.click();
      button.click();
    }
  });
  await expect(stop).toBeDisabled();
  await reconnect.click();
  await expect(page.getByText('任务已取消', { exact: true })).toBeVisible();
  expect(cancellations).toBe(1);
  expect(reads).toBe(2);
});
