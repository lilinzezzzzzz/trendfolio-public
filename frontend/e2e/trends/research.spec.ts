import { expect, test, type Page, type APIRequestContext } from '@playwright/test';
import type { components } from '@/types/api.generated';
import { seedResearchData } from '../fixtures/research-data';

test.beforeAll(seedResearchData);

async function openCompletedResearch(
  page: Page,
  request: APIRequestContext,
  noteExportPending = false,
  hithink: components['schemas']['HithinkSummary'] | null = null,
) {
  const scope = 'a'.repeat(64);
  const taskId = '11111111-1111-4111-8111-111111111111';
  const requestId = '22222222-2222-4222-8222-222222222222';
  const conversationId = '33333333-3333-4333-8333-333333333333';
  const completedAt = '2026-06-08T02:00:00Z';
  const targetRoute = '/targets/515880';
  const marketRoute = '/api/v1/market/515880/research';
  const snapshot: components['schemas']['ResearchSnapshot'] = await (
    await request.get(marketRoute)
  ).json();
  const task: components['schemas']['AgentTaskSnapshot'] = {
    task_id: taskId,
    task_scope_id: scope,
    conversation_id: conversationId,
    status: 'succeeded',
    cancel_requested: false,
    error_code: null,
    error_message: null,
    created_at: completedAt,
    updated_at: completedAt,
    last_seq: 3,
  };
  const scenario: components['schemas']['ForecastScenario'] = {
    direction: 'flat',
    condition: '合成条件',
    outlook: '合成判断',
    invalidation: '合成失效条件',
    supporting_evidence: [{ ref: 'indicators', observation: '合成支持证据' }],
    opposing_evidence: [{ ref: 'indicators', observation: '合成反向证据' }],
  };
  const result: components['schemas']['TargetResearchResult'] = {
    archived_note_id: null,
    note_export_pending: noteExportPending,
    evidence: {
      hithink,
      symbol: '515880',
      context_version: 'b'.repeat(64),
      evidence_version: 'c'.repeat(64),
      framework_version: 'synthetic',
      framework_revision: 'd'.repeat(64),
      strategy_revision: 1,
      calculation_revision: 'e'.repeat(64),
      prepared_at: completedAt,
      evidence_cutoff: '2026-06-05T15:00:00+08:00',
      calendar_source: 'synthetic',
      calendar_coverage_start: '2026-06-01',
      calendar_coverage_end: '2026-06-30',
      forecast_sessions: ['2026-06-08', '2026-06-09', '2026-06-10', '2026-06-11', '2026-06-12'],
      qfq: snapshot.bars.slice(-1),
      metrics: snapshot.trend.metrics,
      indicator_contract: snapshot.trend.indicator_contract,
      key_levels: snapshot.trend.key_levels,
      gaps: [],
    },
    forecast: {
      schema_version: 'etf-forecast-1',
      symbol: '515880',
      start_session: '2026-06-08',
      end_session: '2026-06-12',
      verification: '合成复核标准',
      scenarios: { baseline: scenario, improvement: scenario, deterioration: scenario },
    },
  };
  await page.route(`**${marketRoute}`, (route) =>
    route.fulfill({ json: { ...snapshot, agent_target_research_enabled: true } }),
  );
  await page.route('**/api/v1/agent/connection', (route) =>
    route.fulfill({ json: { task_scope_id: scope, task_submission_enabled: true } }),
  );
  await page.route('**/api/v1/agent/tasks?*', (route) =>
    route.fulfill({ json: { tasks: [task], next_cursor: null } }),
  );
  await page.route(`**/api/v1/market/515880/agent-research/tasks/${taskId}/result`, (route) =>
    route.fulfill({ json: result }),
  );
  await page.goto(targetRoute);
  await page.evaluate(
    (receipt) =>
      sessionStorage.setItem('trendfolio.agent-task.target.515880', JSON.stringify(receipt)),
    { task_scope_id: scope, client_request_id: requestId },
  );
  await page.reload();
  return { taskId, conversationId, evidence: result.evidence };
}

test('返回材料准备前明确确认放弃未留档的预测', async ({ page, request }) => {
  const { conversationId } = await openCompletedResearch(page, request);
  await expect(page.getByRole('heading', { name: '冻结资料' })).toBeVisible();
  await expect(page.getByRole('region', { name: '同花顺补充证据' })).toHaveCount(0);
  const returnButton = page.getByRole('button', { name: '返回材料准备', exact: true });
  const archive = page.getByRole('button', { name: '确认并留档', exact: true });
  await expect(archive).toBeVisible();
  const openConversation = page.getByRole('link', { name: '在 Codex App 中打开' });
  await expect(openConversation).toHaveAttribute('href', `codex://threads/${conversationId}`);
  await expect(openConversation).toHaveClass(/semi-button-with-icon-only/);
  await expect(openConversation).toHaveText('');
  const openHint = page.getByRole('tooltip').filter({ hasText: '在 Codex App 中打开' });
  await expect(openHint).toBeHidden();
  await openConversation.hover();
  await expect(openHint).toBeVisible();
  await returnButton.click();
  const confirm = page.getByRole('dialog', { name: '放弃本次研究结果？' });
  const keep = confirm.getByRole('button', { name: '继续查看', exact: true });
  await expect(keep).toBeFocused();
  await keep.click();
  await expect(confirm).toBeHidden();
  await page.reload();
  await expect(archive).toBeVisible();

  await returnButton.click();
  await confirm.getByRole('button', { name: '放弃结果', exact: true }).click();
  await expect(page.getByRole('button', { name: '准备研究材料', exact: true })).toBeVisible();
  await page.reload();
  await expect(page.getByRole('button', { name: '准备研究材料', exact: true })).toBeVisible();
  await expect(archive).toHaveCount(0);
});

test('笔记已入库且文件异常时需确认后从数据库重新导出', async ({ page, request }) => {
  const { taskId, evidence } = await openCompletedResearch(page, request, true);
  const noteId = '44444444-4444-4444-8444-444444444444';
  const requests: string[] = [];
  await page.route(`**/api/v1/market/515880/agent-research/tasks/${taskId}/archive*`, (route) => {
    requests.push(new URL(route.request().url()).search);
    return route.fulfill({
      json: {
        note_id: noteId,
        created: false,
        context_version: evidence.context_version,
        evidence_version: evidence.evidence_version,
      },
    });
  });

  await expect(page.getByText('笔记已入库，本地文件需要重新导出。')).toBeVisible();
  await expect(page.getByRole('button', { name: '确认并留档', exact: true })).toHaveCount(0);
  const repair = page.getByRole('button', { name: '从数据库重新导出', exact: true });
  const confirm = page.getByRole('dialog', { name: '重新导出研究笔记？' });
  await repair.click();
  await confirm.getByRole('button', { name: /^取\s*消$/ }).click();
  await expect(confirm).toBeHidden();
  expect(requests).toEqual([]);

  await repair.click();
  await confirm.getByRole('button', { name: '确认重新导出', exact: true }).click();
  await expect(page.getByText('研究笔记已留档', { exact: true })).toBeVisible();
  await expect(page.getByText(noteId, { exact: true })).toBeVisible();
  await expect(repair).toHaveCount(0);
  expect(requests).toEqual(['?repair_export=true']);
});

test('重新导出遇到网络错误后仍可在原页面重试', async ({ page, request }) => {
  const { taskId, evidence } = await openCompletedResearch(page, request);
  const noteId = '44444444-4444-4444-8444-444444444444';
  const requests: string[] = [];
  await page.route(`**/api/v1/market/515880/agent-research/tasks/${taskId}/archive*`, (route) => {
    requests.push(new URL(route.request().url()).search);
    if (requests.length === 1) {
      return route.fulfill({
        status: 503,
        json: { code: 'TARGET_RESEARCH_NOTE_EXPORT_FAILED', message: '合成笔记导出失败' },
      });
    }
    if (requests.length === 2) return route.abort('failed');
    return route.fulfill({
      json: {
        note_id: noteId,
        created: false,
        context_version: evidence.context_version,
        evidence_version: evidence.evidence_version,
      },
    });
  });

  const archive = page.getByRole('button', { name: '确认并留档', exact: true });
  const repair = page.getByRole('button', { name: '从数据库重新导出', exact: true });
  const confirm = page
    .getByRole('dialog', { name: '重新导出研究笔记？' })
    .getByRole('button', { name: '确认重新导出', exact: true });

  await archive.click();
  await expect(page.getByRole('alert').filter({ hasText: '合成笔记导出失败' })).toBeVisible();
  await repair.click();
  await confirm.click();
  await expect(page.getByRole('alert').filter({ hasText: '无法连接后端' })).toBeVisible();
  await expect(repair).toBeVisible();
  await expect(repair).toBeEnabled();
  await expect(archive).toHaveCount(0);

  await repair.click();
  await confirm.click();
  await expect(page.getByText('研究笔记已留档', { exact: true })).toBeVisible();
  await expect(page.getByText(noteId, { exact: true })).toBeVisible();
  await expect(repair).toHaveCount(0);
  expect(requests).toEqual(['', '?repair_export=true', '?repair_export=true']);
});

test('查询不到原任务时提示回执可能过期，并可关闭回执', async ({ page, request }) => {
  const symbol = '515880';
  const marketRoute = `/api/v1/market/${symbol}/research`;
  const snapshot = await (await request.get(marketRoute)).json();
  const scope = 'a'.repeat(64);
  await page.addInitScript(
    ({ key, receipt }) => sessionStorage.setItem(key, JSON.stringify(receipt)),
    {
      key: `trendfolio.agent-task.target.${symbol}`,
      receipt: { task_scope_id: scope, client_request_id: '22222222-2222-4222-8222-222222222222' },
    },
  );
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
  const scope = 'a'.repeat(64);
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
    const task: components['schemas']['AgentTaskSnapshot'] = {
      task_id: bound
        ? '11111111-1111-4111-8111-111111111111'
        : '22222222-2222-4222-8222-222222222222',
      task_scope_id: scope,
      status: bound ? 'cancelled' : 'failed',
      conversation_id: bound ? id : null,
      cancel_requested: bound,
      created_at: timestamp,
      updated_at: timestamp,
      last_seq: 3,
      error_code: null,
      error_message: null,
    };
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

for (const [match, count, label] of [
  [true, 8, '一致 · 已比对 8 个价格'],
  [false, 4, '价格或交易日期不一致 · 已比对 4 个价格'],
  [false, 0, '无共同样本，无法核验'],
  [null, 0, '未核验'],
] as const) {
  test(`冻结资料显示同花顺核验结果：${label}`, async ({ page, request }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await openCompletedResearch(page, request, false, {
      nav_date: '2026-06-04',
      unit_nav: '1.2340',
      adj_nav: null,
      nav_fetched_at: '2026-06-05T10:00:00+08:00',
      daily_fetched_at: null,
      window: match === null ? null : ['2026-06-04', '2026-06-05'],
      compared_prices: count,
      prices_match: match,
    });
    const summary = page.getByRole('region', { name: '同花顺补充证据' });
    await expect(summary.getByText(label, { exact: true })).toBeVisible();
    await expect(summary.getByText('2026-06-04', { exact: true })).toBeVisible();
    await expect(summary).toContainText('1.2340 / 未记录');
    expect(await summary.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true);
    if (match === true) {
      await page.getByRole('button', { name: '更新行情', exact: true }).click();
      await expect(page.getByText('515880：已复用本地有效行情', { exact: true })).toBeVisible();
      await expect(summary.getByText(label, { exact: true })).toBeVisible();
      await expect(summary).toContainText('1.2340 / 未记录');
    }
  });
}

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
