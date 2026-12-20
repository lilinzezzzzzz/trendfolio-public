import { expect, test, type Page } from '@playwright/test';

import type { components } from '@/types/api.generated';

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

const running: Task = { ...completed, status: 'running', last_seq: 1, conversation_id: null };
const cancelled: Task = { ...completed, status: 'cancelled', conversation_id: null };
const taskUrl = `${taskRoute}?task=${taskId}`;
const snapshotPath = `**/api/v1/agent/tasks/${taskId}`;
const eventsPath = `${snapshotPath}/events?*`;
function stateLine(task: Task) {
  return JSON.stringify({ type: 'state', seq: task.last_seq, task }) + '\n';
}

test('任务流格式错误后保留回执，手动重连核对快照后再恢复订阅', async ({ page }) => {
  await mockConnection(page);
  const receipt = { task_scope_id: scope, client_request_id: followUpTaskId };
  await page.addInitScript(
    ({ key, receipt }) => sessionStorage.setItem(key, JSON.stringify(receipt)),
    {
      key: receiptKey,
      receipt,
    },
  );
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
  await mockConnection(page);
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
  await mockConnection(page);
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
  await mockConnection(page);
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
  await mockConnection(page);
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

test('项目对话不回查其他范围的回执，清除时保留标的研究回执', async ({ page }) => {
  await mockConnection(page);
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

test('首次提交明确被拒但浏览器无法删除回执时，保留草稿并禁止重试原提交', async ({ page }) => {
  await mockConnection(page);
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

for (const source of ['URL', '回执'] as const) {
  test(`已有会话拒绝来自${source}的其他会话任务，不显示预览或取消入口`, async ({ page }) => {
    await mockConnection(page);
    const foreign = { ...running, conversation_id: followUpTaskId };
    const calls: string[] = [];
    if (source === '回执')
      await page.addInitScript(
        ({ key, receipt }) => sessionStorage.setItem(key, JSON.stringify(receipt)),
        {
          key: 'trendfolio.agent-task.' + threadId,
          receipt: { task_scope_id: scope, client_request_id: taskId },
        },
      );
    await page.route('**/api/v1/agent/conversations/' + threadId, (route) =>
      route.fulfill({
        json: {
          conversation: { id: threadId, title: '合成会话A', updated_at: completed.updated_at },
          messages: [],
          next_cursor: null,
        },
      }),
    );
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
  await mockConnection(page);
  await page.addInitScript(
    ({ key, receipt }) => sessionStorage.setItem(key, JSON.stringify(receipt)),
    {
      key: 'trendfolio.agent-task.' + threadId,
      receipt: { task_scope_id: scope, client_request_id: taskId },
    },
  );
  await page.route('**/api/v1/agent/conversations/' + threadId, (route) =>
    route.fulfill({
      json: {
        conversation: { id: threadId, title: '合成会话A', updated_at: completed.updated_at },
        messages: [],
        next_cursor: null,
      },
    }),
  );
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
  await mockConnection(page);
  await page.route(snapshotPath, (route) => route.fulfill({ json: completed }));
  await page.route('**/api/v1/agent/conversations/' + threadId, (route) =>
    route.fulfill({
      json: {
        conversation: { id: threadId, title: '原生会话A', updated_at: completed.updated_at },
        messages: [],
        next_cursor: null,
      },
    }),
  );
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

test('聊天任务结束后自动回读当前会话，返回列表时显示更新后的标题', async ({ page }) => {
  await mockConnection(page);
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

for (const recovery of ['重试原提交', '再次查找'] as const) {
  for (const edit of [false, true]) {
    test(`${recovery}确认同一提交后${edit ? '保留修改后的草稿' : '清空原草稿'}`, async ({
      page,
    }) => {
      await mockConnection(page);
      const posts: TaskRequest[] = [];
      let lookups = 0;
      await page.route('**/api/v1/agent/tasks', (route) => {
        posts.push(route.request().postDataJSON());
        return posts.length === 1 ? route.abort('failed') : route.fulfill({ json: completed });
      });
      await page.route('**/api/v1/agent/tasks?*', (route) =>
        route.fulfill({ json: { tasks: ++lookups === 1 ? [] : [completed], next_cursor: null } }),
      );
      await page.route('**/api/v1/agent/conversations/' + threadId, (route) =>
        route.fulfill({
          json: {
            conversation: { id: threadId, title: '已确认会话', updated_at: completed.updated_at },
            messages: [],
            next_cursor: null,
          },
        }),
      );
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

test('恢复任务完成时历史首读仍在途，旧响应不会成为最终会话', async ({ page }) => {
  await mockConnection(page);
  const conversation = { id: threadId, title: '历史首读测试', updated_at: completed.updated_at };
  let reads = 0;
  let finishOld = () => {};
  const old = new Promise<void>((resolve) => {
    finishOld = resolve;
  });
  let started = () => {};
  const first = new Promise<void>((resolve) => {
    started = resolve;
  });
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

test('超过原提交重试期限后保留回查入口，不重新提交', async ({ page }) => {
  await mockConnection(page);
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

test('暂停的任务流收到取消请求后仍可重连确认终态，不重复取消', async ({ page }) => {
  await mockConnection(page);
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
});
