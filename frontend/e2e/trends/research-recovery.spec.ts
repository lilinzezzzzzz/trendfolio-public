import { expect, test } from '@playwright/test';
import type { components } from '@/types/api.generated';
import { deferred } from '../fixtures/deferred';
import { scope } from '../fixtures/agent-connection';
import { taskSnapshot, installReceipt } from '../fixtures/agent-tasks';
import { openCompletedResearch } from '../fixtures/target-research';
import { seedResearchData } from '../fixtures/research-data';

test.beforeAll(seedResearchData);

test('查询不到原任务时提示回执可能过期，并可关闭回执', async ({ page, request }) => {
  const symbol = '515880';
  const marketRoute = `/api/v1/market/${symbol}/research`;
  const snapshot = await (await request.get(marketRoute)).json();
  await installReceipt(page, `trendfolio.agent-task.target.${symbol}`, {
    task_scope_id: scope,
    client_request_id: '22222222-2222-4222-8222-222222222222',
  });
  await page.route(`**${marketRoute}`, (route) =>
    route.fulfill({ json: { ...snapshot, agent_target_research_enabled: true } }),
  );
  await page.route('**/api/v1/agent/connection', (route) =>
    route.fulfill({ json: { task_scope_id: scope, task_submission_enabled: true } }),
  );
  let lookupFails = true;
  await page.route('**/api/v1/agent/tasks?*', (route) =>
    lookupFails
      ? route.fulfill({ status: 503, json: { message: '合成回执查询失败' } })
      : route.fulfill({ json: { tasks: [], next_cursor: null } }),
  );

  await page.goto(`/targets/${symbol}`);
  const section = page.getByRole('region', { name: 'Codex 趋势研究' });
  const missing = section.getByText('当前找不到原任务，回执可能已过期。');
  await expect(section.getByText('合成回执查询失败')).toBeVisible();
  await expect(missing).toBeHidden();
  lookupFails = false;
  await section.getByRole('button', { name: '查询原任务' }).click();
  await expect(missing).toBeVisible();
  await section.getByRole('button', { name: '关闭回执' }).click();
  await expect(missing).toBeHidden();
  await expect(section.getByRole('button', { name: '准备研究材料' })).toBeVisible();
});

test('标的研究在提交结果未知时保留原证据版本与回执，切换标的不会串用聊天任务', async ({
  page,
  request,
}) => {
  const { evidence, taskId } = await openCompletedResearch(page, request);
  const targetKey = 'trendfolio.agent-task.target.515880';
  const chatKey = 'trendfolio.agent-task.new';
  const chatReceipt = JSON.stringify({ task_scope_id: 'a'.repeat(64), client_request_id: taskId });
  await page.evaluate(
    ({ targetKey, chatKey, chatReceipt }) => {
      sessionStorage.removeItem(targetKey);
      sessionStorage.setItem(chatKey, chatReceipt);
    },
    { targetKey, chatKey, chatReceipt },
  );
  const submissions: components['schemas']['TargetResearchSubmission'][] = [];
  const lookups: URLSearchParams[] = [];
  const base = '**/api/v1/market/515880/agent-research';
  await page.route(base + '/prepare', (route) => route.fulfill({ json: evidence }));
  await page.route(base + '/tasks', (route) => {
    submissions.push(route.request().postDataJSON());
    return route.abort('failed');
  });
  await page.route('**/api/v1/agent/tasks?*', (route) => {
    lookups.push(new URL(route.request().url()).searchParams);
    return route.fulfill({ json: { tasks: [], next_cursor: null } });
  });
  const url = '/targets/515880?task=' + taskId;
  await page.goto(url);
  await page.getByRole('button', { name: '准备研究材料', exact: true }).click();
  await page.getByRole('button', { name: '确认并提交给 Codex' }).click();
  const retry = page.getByRole('button', { name: '重试原提交' });
  await retry.click();
  await expect.poll(() => lookups.length).toBe(2);
  const first = submissions[0];
  if (!first) throw new Error('未提交合成研究');
  expect(submissions).toEqual([first, first]);
  expect(first.context_version).toBe(evidence.context_version);
  const receipt = { task_scope_id: 'a'.repeat(64), client_request_id: first.client_request_id };
  expect(first.client_request_id).not.toBe(taskId);
  expect(await page.evaluate((key) => sessionStorage.getItem(key), targetKey)).toBe(
    JSON.stringify(receipt),
  );
  await page.goto('/targets/588170');
  await expect(page.getByRole('region', { name: '当前趋势状态' })).toBeVisible();
  await expect(retry).toHaveCount(0);
  await page.goto(url);
  await expect(page.getByText('当前找不到原任务，回执可能已过期。')).toBeVisible();
  await expect(retry).toHaveCount(0);
  expect(lookups).toHaveLength(3);
  for (const query of lookups) expect(Object.fromEntries(query)).toEqual(receipt);
  await page.getByRole('button', { name: '关闭回执' }).click();
  await expect(page.getByRole('button', { name: '准备研究材料', exact: true })).toBeVisible();
  expect(new URL(page.url()).searchParams.get('task')).toBe(taskId);
  expect(await page.evaluate((key) => sessionStorage.getItem(key), chatKey)).toBe(chatReceipt);
});

test('回执恢复研究终态时，仅已绑定原生会话的任务会刷新聊天列表', async ({ page }) => {
  const id = '33333333-3333-4333-8333-333333333333';
  const timestamp = '2026-06-08T02:00:00Z';
  let bound = false;
  const listReads: boolean[] = [];
  await page.route('**/api/v1/agent/conversations', (route) => {
    listReads.push(bound);
    const title = bound ? '绑定后的会话' : '原会话';
    return route.fulfill({
      json: { conversations: [{ id, title, updated_at: timestamp }], next_cursor: null },
    });
  });
  await page.route('**/api/v1/agent/connection', (route) =>
    route.fulfill({
      json: { harness: 'codex', task_scope_id: scope, task_submission_enabled: true },
    }),
  );
  const writes: string[] = [];
  await page.route('**/api/v1/market/515880/agent-research/**', (route) => {
    writes.push(route.request().url());
    return route.abort();
  });
  await page.route('**/api/v1/agent/tasks?*', (route) => {
    const task = taskSnapshot({
      task_id: bound
        ? '11111111-1111-4111-8111-111111111111'
        : '22222222-2222-4222-8222-222222222222',
      task_scope_id: scope,
      status: bound ? 'cancelled' : 'failed',
      conversation_id: bound ? id : null,
      cancel_requested: bound,
      created_at: timestamp,
      last_seq: 3,
    });
    return route.fulfill({ json: { tasks: [task], next_cursor: null } });
  });
  await page.goto('/chat');
  const nav = page.getByRole('navigation', { name: '主导航' });
  await expect(page.getByRole('link', { name: '原会话', exact: true })).toBeVisible();
  for (const hasConversation of [false, true]) {
    bound = hasConversation;
    await page.evaluate((scope) => {
      sessionStorage.setItem(
        'trendfolio.agent-task.target.515880',
        JSON.stringify({
          task_scope_id: scope,
          client_request_id: crypto.randomUUID(),
        }),
      );
    }, scope);
    await nav.getByRole('link', { name: '标的中心' }).click();
    await page.getByRole('link', { name: /515880/ }).click();
    await expect(page.getByText(bound ? '研究已取消' : '研究失败', { exact: true })).toBeVisible();
    await nav.getByRole('link', { name: 'Codex 对话' }).click();
    await expect(
      page.getByRole('link', { name: bound ? '绑定后的会话' : '原会话', exact: true }),
    ).toBeVisible();
  }
  expect(listReads).toEqual([false, true]);
  expect(writes).toEqual([]);
});

test('研究回执范围已变化时只允许关闭，不回查或重试', async ({ page, request }) => {
  const path = '/api/v1/market/515880/research';
  const snapshot = await (await request.get(path)).json();
  const key = 'trendfolio.agent-task.target.515880';
  await page.addInitScript(
    (key) =>
      sessionStorage.setItem(
        key,
        JSON.stringify({
          task_scope_id: 'a'.repeat(64),
          client_request_id: '22222222-2222-4222-8222-222222222222',
        }),
      ),
    key,
  );
  await page.route('**' + path, (route) =>
    route.fulfill({ json: { ...snapshot, agent_target_research_enabled: true } }),
  );
  await page.route('**/api/v1/agent/connection', (route) =>
    route.fulfill({ json: { task_scope_id: 'b'.repeat(64), task_submission_enabled: true } }),
  );
  const requests: string[] = [];
  await page.route(/\/api\/v1\/(agent\/tasks|market\/515880\/agent-research)/, (route) => {
    requests.push(route.request().url());
    return route.abort();
  });
  await page.goto('/targets/515880');
  const section = page.getByRole('region', { name: 'Codex 趋势研究' });
  await expect(section.getByText('需要原 Codex 账号和工作区才能查询该回执。')).toBeVisible();
  await expect(section.getByRole('button', { name: /查询原任务|重试原提交|取消研究/ })).toHaveCount(
    0,
  );
  await section.getByRole('button', { name: '关闭回执' }).click();
  await expect(section.getByRole('button', { name: '准备研究材料' })).toBeVisible();
  expect(await page.evaluate((key) => sessionStorage.getItem(key), key)).toBeNull();
  expect(requests).toEqual([]);
});

test('研究范围重新核验失败时停用旧权限，恢复后重试仍使用原冻结版本', async ({ page, request }) => {
  const { evidence } = await openCompletedResearch(page, request);
  const key = 'trendfolio.agent-task.target.515880';
  await page.evaluate((key) => sessionStorage.removeItem(key), key);
  let failed = false;
  const check = deferred();
  await page.route('**/api/v1/agent/connection', async (route) => {
    if (failed) {
      await check.promise;
      return route.fulfill({ status: 403, json: { message: '合成连接核验失败' } });
    }
    return route.fulfill({ json: { task_scope_id: scope, task_submission_enabled: true } });
  });
  const posts: components['schemas']['TargetResearchSubmission'][] = [];
  const base = '**/api/v1/market/515880/agent-research';
  let prepares = 0;
  await page.route(base + '/prepare', (route) => {
    prepares++;
    return route.fulfill({ json: evidence });
  });
  await page.route(base + '/tasks', (route) => {
    posts.push(route.request().postDataJSON());
    failed = true;
    return route.fulfill({
      status: 409,
      json: { code: 'AGENT_TASK_SCOPE_CHANGED', message: '模拟范围变更' },
    });
  });
  const reads: string[] = [];
  await page.route('**/api/v1/agent/tasks?*', (route) => {
    reads.push(route.request().url());
    return route.abort();
  });
  await page.goto('/targets/515880');
  const section = page.getByRole('region', { name: 'Codex 趋势研究' });
  await section.getByRole('button', { name: '准备研究材料', exact: true }).click();
  await section.getByRole('button', { name: '确认并提交给 Codex' }).click();
  try {
    await expect(section.getByText('正在重新核验 Codex 连接…')).toBeVisible();
    await expect(
      section.getByRole('button', { name: /查询原任务|重试原提交|确认并提交给 Codex/ }),
    ).toHaveCount(0);
    expect(posts).toHaveLength(1);
  } finally {
    check.release();
  }
  await expect(section.getByText(/合成连接核验失败/)).toBeVisible();
  await expect(section.getByRole('button', { name: '关闭回执' })).toBeVisible();
  await expect(section.getByRole('button', { name: /查询原任务|重试原提交/ })).toHaveCount(0);
  expect(posts).toHaveLength(1);
  expect(posts[0]?.context_version).toBe(evidence.context_version);
  const receipt = await page.evaluate((key) => sessionStorage.getItem(key), key);
  expect(receipt).toBeTruthy();
  failed = false;
  await section.getByRole('button', { name: '重试', exact: true }).click();
  await section.getByRole('button', { name: '重试原提交' }).click();
  await expect(section.getByText(/合成连接核验失败/)).toBeVisible();
  expect(posts).toEqual([posts[0], posts[0]]);
  expect(prepares).toBe(1);
  expect(reads).toEqual([]);
  expect(await page.evaluate((key) => sessionStorage.getItem(key), key)).toBe(receipt);
  await section.getByRole('button', { name: '关闭回执' }).click();
  await expect(section.getByRole('button', { name: '确认并提交给 Codex' })).toBeDisabled();
  await section.getByText('查看证据明细与版本').click();
  await expect(section.getByText(new RegExp(evidence.evidence_version))).toBeVisible();
});
