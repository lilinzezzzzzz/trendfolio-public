import { expect, test, type APIRequestContext, type Locator, type Page } from '@playwright/test';
import type { components } from '../src/types/api.generated';
import { seedResearchData } from './fixtures/research-data';

test.beforeAll(seedResearchData);

async function openCompletedResearch(
  page: Page,
  request: APIRequestContext,
  noteExportPending = false,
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

test('均线开关重绘图表且切换标的保持正确口径', async ({ page, request }) => {
  await page.goto('/targets/515880');
  await expect(page.getByRole('img', { name: 'ETF行情数据图表', exact: true })).toHaveCount(1);
  const ma5 = page.getByRole('checkbox', { name: 'MA5', exact: true });
  const ma10 = page.getByRole('checkbox', { name: 'MA10', exact: true });
  const ma20 = page.getByRole('checkbox', { name: 'MA20', exact: true });
  const ma30 = page.getByRole('checkbox', { name: 'MA30', exact: true });
  const ma60 = page.getByRole('checkbox', { name: 'MA60', exact: true });
  await expect(ma5).toBeChecked();
  await expect(ma10).toBeChecked();
  await expect(ma20).toBeChecked();
  await expect(ma30).not.toBeChecked();
  await expect(ma60).not.toBeChecked();
  const canvas = page
    .getByRole('img', { name: 'ETF行情数据图表', exact: true })
    .first()
    .locator('canvas');
  await expect(canvas).toBeVisible();
  const chartCard = page.getByRole('group', { name: '显示参考线', exact: true }).locator('..');
  await chartCard.screenshot({ path: test.info().outputPath('moving-averages-default.png') });
  const checksum = () =>
    canvas.evaluate(async (node) => {
      if (!(node instanceof HTMLCanvasElement)) throw new Error('Missing canvas');
      const digest = await crypto.subtle.digest(
        'SHA-256',
        new TextEncoder().encode(node.toDataURL()),
      );
      return Array.from(new Uint8Array(digest))
        .map((value) => value.toString(16).padStart(2, '0'))
        .join('');
    });
  const before = await checksum();
  await page.getByRole('group', { name: '显示参考线' }).getByText('MA30', { exact: true }).click();
  await expect(ma30).toBeChecked();
  await expect.poll(checksum).not.toBe(before);
  await chartCard.screenshot({ path: test.info().outputPath('moving-averages-with-ma30.png') });
  await ma5.focus();
  await page.keyboard.press('Space');
  await expect(ma5).not.toBeChecked();
  // 回到无均线的同一画面，验证显示开关不会重置用户缩放。
  for (const line of [ma10, ma20, ma30]) {
    await line.press('Space');
    await expect(line).not.toBeChecked();
  }
  const breadcrumbs = page.getByRole('navigation', { name: '面包屑' });
  await breadcrumbs.hover();
  const unzoomed = await checksum();
  await canvas.hover({ position: { x: 350, y: 160 } });
  await page.mouse.wheel(0, -500);
  await breadcrumbs.hover();
  await expect.poll(checksum).not.toBe(unzoomed);
  const zoomed = await checksum();
  const sameCanvas = await canvas.elementHandle();
  await ma30.press('Space');
  await expect(ma30).toBeChecked();
  await ma30.press('Space');
  await expect(ma30).not.toBeChecked();
  await expect.poll(checksum).toBe(zoomed);
  expect(await sameCanvas?.evaluate((node) => node.isConnected)).toBe(true);
  await page.getByRole('combobox', { name: '研究标的', exact: true }).click();
  await page.getByRole('option', { name: /^588170/ }).click();
  await expect(page.getByText('synthetic-e2e-only', { exact: false }).first()).toBeVisible();
  const chart = await (await request.get('/api/v1/market/588170/research')).json();
  const context = await (await request.get('/api/v1/workflow/context')).json();
  expect(
    context.trends.find((value: { symbol: string }) => value.symbol === '588170').metrics,
  ).toEqual(chart.trend.metrics);
  expect(chart.trend.metrics.ma5).toBe(chart.bars.at(-1).ma5);
  expect(chart.trend.metrics.ma30).toBe(chart.bars.at(-1).ma30);
  expect(chart.trend.indicator_contract.ma_windows).toEqual([5, 10, 20, 30, 60]);
});

test('自定义短期均线默认显示，中期命中固定周期时保留原开关和默认值', async ({ page, request }) => {
  const path = '/api/v1/market/515880/research';
  const snapshot: components['schemas']['ResearchSnapshot'] = await (
    await request.get(path)
  ).json();
  const { trend, bars } = snapshot;
  trend.strategy_parameters.fast_ma_window = 7;
  trend.strategy_parameters.slow_ma_window = 60;
  trend.metrics.strategy_fast_ma = 1.23456;
  for (const bar of bars) {
    bar.strategy_fast_ma = 1.23456;
    bar.strategy_slow_ma = bar.ma60;
  }
  const previous = bars.at(-2);
  const latest = bars.at(-1);
  if (!previous || !latest) throw new Error('缺少合成日线');
  previous.close = '2.00';
  latest.close = '1.90';
  await page.route('**' + path, (route) => route.fulfill({ json: snapshot }));
  await page.goto('/targets/515880');
  const group = page.getByRole('group', { name: '显示参考线' });
  const custom = group.getByRole('checkbox', { name: 'MA7（规则短期）' });
  await expect(custom).toBeChecked();
  await expect(group.getByRole('checkbox', { name: /^MA60/ })).toHaveCount(1);
  await expect(group.getByRole('checkbox', { name: 'MA60', exact: true })).not.toBeChecked();
  await expect(page.getByText('1.2346', { exact: true })).toBeVisible();
  await expect(
    page.getByRole('region', { name: '当前趋势状态' }).getByText('-5.00%', { exact: true }),
  ).toBeVisible();
  await custom.press('Space');
  await expect(custom).not.toBeChecked();
  await page.getByText('均线与价格口径', { exact: true }).click();
  await expect(page.getByText(/默认显示 MA5\/MA10\/MA20，MA30\/MA60 可按需开启/)).toBeVisible();
});

test('本地趋势预测手动生成三个周期，版本或标的变化后清除结果', async ({ page, request }) => {
  const calls: string[] = [];
  const writes: string[] = [];
  page.on('request', (request) => {
    if (/\/market\/\d+\/forecast$/.test(new URL(request.url()).pathname)) calls.push(request.url());
    if (request.method() !== 'GET') writes.push(request.url());
  });
  await page.goto('/targets/515880');
  const panel = page.getByRole('region', { name: '未来趋势预测', exact: true });
  const generate = panel.getByRole('button', { name: '生成趋势预测', exact: true });
  await expect(generate).toBeEnabled();
  await expect(generate).toHaveAccessibleDescription('60 日对数趋势外推 · log-trend-0.1.0');
  expect(calls).toEqual([]);
  const responsePromise = page.waitForResponse((response) =>
    /\/market\/515880\/forecast$/.test(new URL(response.url()).pathname),
  );
  await generate.click();
  const response = await responsePromise;
  expect(response.status()).toBe(200);
  const result = await response.json();
  expect(result.horizons.map((value: { horizon_days: number }) => value.horizon_days)).toEqual([
    5, 10, 20,
  ]);
  await expect(panel.getByRole('status').filter({ hasText: '预测已生成' })).toBeVisible();
  for (const days of [5, 10, 20]) {
    await expect(
      panel.getByRole('article', { name: `未来${days}个交易日预测`, exact: true }),
    ).toBeVisible();
  }
  expect(calls).toHaveLength(1);
  await panel.screenshot({ path: test.info().outputPath('forecast-desktop.png') });
  await page.setViewportSize({ width: 390, height: 844 });
  await expect
    .poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    .toBe(true);
  await panel.screenshot({ path: test.info().outputPath('forecast-mobile.png') });
  const snapshot = await (await request.get('/api/v1/market/515880/research')).json();
  expect(result.source_revision).toBe(snapshot.revision);
  await page.route('**/api/v1/market/515880/research', (route) =>
    route.fulfill({
      json: { ...snapshot, revision: 'f'.repeat(64) },
    }),
  );
  await page.getByText('趋势依据与数据质量', { exact: true }).click();
  await page.getByRole('button', { name: '刷新本地结果', exact: true }).click();
  await expect(panel.getByRole('button', { name: '生成趋势预测', exact: true })).toBeVisible();
  await expect(panel.getByRole('article')).toHaveCount(0);
  await page.getByRole('combobox', { name: '研究标的', exact: true }).click();
  await page.getByRole('option', { name: /^588170/ }).click();
  await expect(panel.getByRole('button', { name: '生成趋势预测', exact: true })).toBeVisible();
  await expect(panel.getByRole('article')).toHaveCount(0);
  expect(calls).toHaveLength(1);
  expect(writes).toEqual([]);
});

test('预测、资料和证据卡片按内容区宽度换列', async ({ page }) => {
  async function expectColumns(grid: Locator, columns: number) {
    await expect(grid).toBeVisible();
    await expect
      .poll(() =>
        grid.evaluate((element) => {
          const cards = Array.from(element.children, (card) => card.getBoundingClientRect());
          return {
            columns: new Set(cards.map((card) => card.left)).size,
            readable: cards.every((card) => card.width >= 240),
            fits: element.scrollWidth <= element.clientWidth,
          };
        }),
      )
      .toEqual({ columns, readable: true, fits: true });
  }

  await page.goto('/targets/515880');
  const forecast = page.getByRole('region', { name: '未来趋势预测', exact: true });
  await forecast.getByRole('button', { name: '生成趋势预测', exact: true }).click();
  await page.getByText('趋势依据与数据质量', { exact: true }).click();
  const forecastGrid = forecast.locator('.forecast-grid');
  const evidenceGrid = page.locator('.evidence-grid');
  const viewports = [
    { width: 390, height: 844, forecast: 1, evidence: 1, materials: 1 },
    { width: 900, height: 1000, forecast: 2, evidence: 2, materials: 2 },
    { width: 1440, height: 900, forecast: 3, evidence: 4, materials: 2 },
  ];

  for (const { width, height, forecast, evidence } of viewports) {
    await page.setViewportSize({ width, height });
    await expectColumns(forecastGrid, forecast);
    await expectColumns(evidenceGrid, evidence);
    await forecastGrid.screenshot({ path: test.info().outputPath(`forecast-grid-${width}.png`) });
  }

  await page.setViewportSize({ width: 900, height: 1000 });
  const navigationToggle = page.getByRole('button', { name: '切换导航' });
  await navigationToggle.click();
  await expectColumns(forecastGrid, 3);
  await expectColumns(evidenceGrid, 3);
  await navigationToggle.click();

  await page.getByRole('tab', { name: '行情资料' }).click();
  const materialGrid = page.locator('.material-grid');
  for (const { width, height, materials } of viewports) {
    await page.setViewportSize({ width, height });
    await expectColumns(materialGrid, materials);
  }
});

test('本地预测读取失败后可手动重试', async ({ page }) => {
  const url = /\/api\/v1\/market\/\d+\/forecast(?:\?.*)?$/;
  await page.route(url, (route) =>
    route.fulfill({
      status: 503,
      json: { code: 'TEST_FORECAST_FAILURE', message: 'synthetic-forecast-failure' },
    }),
  );
  await page.goto('/targets/515880');
  const panel = page.getByRole('region', { name: '未来趋势预测', exact: true });
  const button = panel.getByRole('button', { name: '生成趋势预测', exact: true });
  await expect(button).toBeEnabled();
  await button.click();
  await expect(
    panel.getByRole('alert').filter({ hasText: 'synthetic-forecast-failure' }),
  ).toBeVisible();
  await expect(button).toBeEnabled();
  await page.unroute(url);
  await button.click();
  await expect(panel.getByRole('article')).toHaveCount(3);
});

test('数据未核实不能生成趋势预测', async ({ page, request }) => {
  const snapshot = await (await request.get('/api/v1/market/515880/research')).json();
  const calls: string[] = [];
  await page.route('**/api/v1/market/515880/research', (route) =>
    route.fulfill({
      json: {
        ...snapshot,
        trend: {
          ...snapshot.trend,
          is_current_verified: false,
          quality_warnings: ['synthetic-forecast-gap'],
          market_status: {
            ...snapshot.trend.market_status,
            status: 'needs_verification',
            warnings: ['synthetic-forecast-gap'],
          },
        },
      },
    }),
  );
  page.on('request', (request) => {
    if (/\/market\/\d+\/forecast$/.test(new URL(request.url()).pathname)) calls.push(request.url());
  });
  await page.goto('/targets/515880');
  const panel = page.getByRole('region', { name: '未来趋势预测', exact: true });
  await expect(panel.getByRole('button', { name: '生成趋势预测', exact: true })).toBeDisabled();
  await panel.getByRole('button', { name: '查看行情资料', exact: true }).click();
  const materials = page.getByRole('tab', { name: '行情资料', selected: true });
  await expect(materials).toBeFocused();
  await expect(page.getByRole('region', { name: '本地行情与来源' })).toBeVisible();
  expect(calls).toEqual([]);
});

test('窄屏无整页横向溢出，均线控件可键盘操作', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/targets/515880');
  const ma5 = page.getByRole('checkbox', { name: 'MA5', exact: true });
  await expect(ma5).toBeChecked();
  await ma5.focus();
  await page.keyboard.press('Space');
  await expect(ma5).not.toBeChecked();
  await expect
    .poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    .toBe(true);
});

test('趋势页无需读取持仓账户', async ({ page }) => {
  const accountRequests: string[] = [];
  await page.route('**/api/v1/portfolio', (route) => {
    accountRequests.push(route.request().url());
    return route.abort();
  });
  await page.goto('/targets/515880');
  await expect(page.getByRole('heading', { name: /515880 · 合成通信测试ETF/ })).toBeVisible();
  await expect(page.getByRole('heading', { name: '当前趋势状态', exact: true })).toBeVisible();
  await expect(page.getByRole('img', { name: 'ETF行情数据图表', exact: true })).toHaveCount(1);
  expect(accountRequests).toEqual([]);
});

test('趋势预测行情读取失败时仍可手动刷新恢复', async ({ page }) => {
  await page.route('**/api/v1/market/*/research', (route) =>
    route.fulfill({
      status: 503,
      json: { code: 'TEST_RESEARCH_READ_FAILURE', message: 'synthetic-research-read-failure' },
    }),
  );
  await page.goto('/targets/515880');
  await expect(
    page.getByRole('alert').filter({ hasText: 'synthetic-research-read-failure' }),
  ).toBeVisible();
  await page.unroute('**/api/v1/market/*/research');
  await page.getByRole('button', { name: '重试读取趋势', exact: true }).click();
  await expect(page.getByRole('heading', { name: '当前趋势状态', exact: true })).toBeVisible();
  await expect(
    page.getByRole('alert').filter({ hasText: 'synthetic-research-read-failure' }),
  ).toHaveCount(0);
  await page.route('**/api/v1/workflow/materials', (route) =>
    route.fulfill({
      status: 503,
      json: { code: 'TEST_DETAIL_FAILURE', message: 'synthetic-detail-material-failure' },
    }),
  );
  await page.goto('/targets/515880?tab=materials');
  await expect(
    page.getByRole('alert').filter({ hasText: 'synthetic-detail-material-failure' }),
  ).toBeVisible();
  await page.unroute('**/api/v1/workflow/materials');
  await page.getByRole('button', { name: '重新读取资料状态' }).click();
  await expect(page.getByRole('region', { name: '本地行情与来源' })).toBeVisible();
});

test('K线提示保持开收低高数值对应并显示日涨跌幅', async ({ page }) => {
  await page.goto('/targets/515880');
  const canvas = page
    .getByRole('img', { name: 'ETF行情数据图表', exact: true })
    .first()
    .locator('canvas');
  await expect(canvas).toBeVisible();
  await canvas.hover({ position: { x: 350, y: 180 } });
  const prices: Record<string, number> = {};
  for (const label of ['开盘价', '收盘价', '最低价', '最高价']) {
    const item = page.getByText(label, { exact: true });
    await expect(item).toBeVisible();
    const line = await item.locator('..').innerText();
    const value = line.match(/\d[\d,]*(?:\.\d+)?/)?.[0];
    expect(value).toBeDefined();
    prices[label] = Number(value?.replaceAll(',', ''));
  }
  // 合成样本的开收相同，高低分别相差 0.02；同时防止翻译错位改变价格含义。
  expect(prices['收盘价']).toBe(prices['开盘价']);
  expect(prices['最低价']).toBeCloseTo((prices['开盘价'] ?? 0) - 0.02, 5);
  expect(prices['最高价']).toBeCloseTo((prices['开盘价'] ?? 0) + 0.02, 5);
  // 合成收盘价逐日增加 0.01，即使当天开收相同，日涨跌幅仍为正。
  const previousClose = (prices['收盘价'] ?? 0) - 0.01;
  const change = page.getByText('涨跌幅', { exact: true }).locator('..');
  await expect(change).toContainText(`+${((0.01 / previousClose) * 100).toFixed(2)}%`);
  for (const label of ['open', 'close', 'lowest', 'highest']) {
    await expect(page.getByText(label, { exact: true })).toHaveCount(0);
  }
});

test('标的详情以键盘切换趋势和行情资料时保持标的且不采集', async ({ page, request }) => {
  const snapshot = await (await request.get('/api/v1/market/588170/research')).json();
  const longSource = 'synthetic-long-source-' + 'source'.repeat(24);
  await page.route('**/api/v1/market/588170/research', (route) =>
    route.fulfill({
      json: {
        ...snapshot,
        trend: {
          ...snapshot.trend,
          market_status: { ...snapshot.trend.market_status, source: longSource },
        },
      },
    }),
  );
  const writes: string[] = [];
  page.on('request', (request) => {
    if (request.method() !== 'GET') writes.push(request.url());
  });
  await page.goto('/targets/588170');
  const evidence = page.getByRole('region', { name: '行情与指标', exact: true });
  const marketChart = evidence.getByRole('img', { name: 'ETF行情数据图表' });
  await expect(marketChart).toHaveCount(1);
  await expect(evidence.getByRole('checkbox', { name: 'MA20', exact: true })).toBeChecked();
  await page.screenshot({ path: test.info().outputPath('research-desktop.png'), fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  await expect
    .poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    .toBe(true);
  await page.screenshot({ path: test.info().outputPath('research-mobile.png'), fullPage: true });
  await evidence.getByRole('tab', { name: '成交量', exact: true }).focus();
  await page.keyboard.press('Enter');
  await expect(marketChart).toHaveCount(1);
  await evidence.getByRole('tab', { name: '关键高低点', exact: true }).click();
  await expect(evidence.getByRole('region', { name: '关键高低点表' })).toBeVisible();
  await expect(evidence).toContainText(longSource);
  const trendTab = page.getByRole('tab', { name: '趋势与预测' });
  const materialsTab = page.getByRole('tab', { name: '行情资料' });
  await trendTab.focus();
  await page.keyboard.press('ArrowRight');
  await expect(materialsTab).toBeFocused();
  await expect(trendTab).toHaveAttribute('aria-selected', 'true');
  await page.keyboard.press('Enter');
  await expect(page).toHaveURL(/\/targets\/588170\?tab=materials$/);
  await expect(page.getByRole('region', { name: '本地行情与来源' })).toBeVisible();
  await expect(page.getByRole('img', { name: 'ETF行情数据图表' })).toHaveCount(0);
  await trendTab.click();
  await expect(page.getByRole('combobox', { name: '研究标的', exact: true })).toContainText(
    '588170',
  );
  expect(writes).toEqual([]);
});

test('手动盘中回看按日期与截止隔离，缺口可重试，真实时点须单独选择', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const symbol = '515880';
  const day = '2026-08-10';
  const stamp = day + 'T10:15:09+08:00';
  let attempts = 0;
  await page.route('**/market/515880/intraday?*', (route) => {
    const date = new URL(route.request().url()).searchParams.get('trade_date');
    return route.fulfill({
      json: {
        symbol,
        trade_date: date,
        gaps: [],
        reports: [],
        quotes:
          date === day
            ? [
                {
                  symbol,
                  source: '模拟报价',
                  quote_time: stamp,
                  fetched_at: stamp,
                  price: 1.234,
                  iopv: 1.23,
                  premium_pct: 0.3252,
                  bids: [],
                  asks: [],
                  bid_total_lots: null,
                  ask_total_lots: null,
                  order_book_imbalance_pct: null,
                },
              ]
            : [],
      },
    });
  });
  await page.route('**/market/515880/intraday/collect', (route) => {
    expect(route.request().postDataJSON()).toEqual({
      trade_date: day,
      cutoff: '10:15',
      refresh: false,
    });
    attempts++;
    if (attempts === 1)
      return route.fulfill({
        status: 504,
        json: { code: 'INTRADAY_TIMEOUT', message: '本次超时' },
      });
    const report: components['schemas']['IntradayReport'] = {
      symbol,
      trade_date: day,
      cutoff: '10:15',
      generated_at: stamp,
      context_version: 'test',
      request_id: 'example',
      source: '模拟分钟',
      status: 'partial',
      gaps: ['分笔样本不足'],
      evidence_mode: '事后重建',
      windows: {
        '5m': {
          status: 'partial',
          current: { volume_shares: 345000000, missing: [] },
          start_minute: '10:11',
          end_minute: '10:15',
          samples: {},
          periods: {},
        },
      },
      motion: [],
      phases: [],
      profiles: [{ days: 5, sessions: [], valid_count: 0, gaps: {} }],
      flows: [],
    };
    return route.fulfill({ json: report });
  });
  await page.goto('/targets/' + symbol);
  await page.getByText('盘中量价与历史回看', { exact: true }).click();
  await page.getByLabel('交易日', { exact: true }).fill(day);
  await page.getByLabel('截止分钟').fill('10:15');
  await expect(page.getByText(/10:15:00 无快照/)).toBeVisible();
  await expect(page.getByText('市价 1.234 元')).toHaveCount(0);
  await page.getByLabel(/实际报价时点/).selectOption(stamp);
  await expect(page.getByText('市价 1.234 元')).toBeVisible();
  expect(attempts).toBe(0);
  await page.getByRole('button', { name: '获取同窗指标' }).click();
  await page.getByRole('button', { name: '重试采集' }).click();
  await expect(page.getByText(/部分数据待核实 · 分笔样本不足/)).toBeVisible();
  await expect(page.getByRole('region', { name: '历史同窗成交量' })).toContainText('3.45');
  expect(await page.evaluate(() => document.body.scrollWidth <= window.innerWidth)).toBe(true);
  await page.getByLabel('截止分钟').fill('10:20');
  await expect(page.getByRole('region', { name: '历史同窗成交量' })).toHaveCount(0);
  await page.getByLabel('交易日', { exact: true }).fill('2026-08-11');
  await expect(page.getByText(/当日没有可核实/)).toBeVisible();
  expect(attempts).toBe(2);
});

test('日内回看显示 60 分钟四段与分侧推动，旧记录保留缺口', async ({ page }) => {
  const symbol = '515880';
  const day = '2026-08-10';
  const stamp = day + 'T14:02:00+08:00';
  const prior: components['schemas']['IntradayReport'] = {
    symbol,
    trade_date: day,
    source: '模拟分钟',
    status: 'ready',
    gaps: [],
    evidence_mode: '事后重建',
    context_version: 'old',
    request_id: 'old-id',
    generated_at: stamp,
    cutoff: '10:00',
    windows: {},
    motion: [],
    flows: [],
    phases: [],
    profiles: [],
  };
  const sample: components['schemas']['TrendPeriod'] = {
    start: '13:03',
    end: '14:02',
    prior_minute: '13:02',
    p0: 1.1,
    close: 1.08,
    high: 1.11,
    high_at: '13:05',
    low: 1.02,
    low_at: '13:50',
    change_bp: -181.82,
    buy_cny: 2e8,
    sell_cny: 4e8,
    bp_per_100m_cny: -30.3,
    buy_bp_per_100m_cny: -90.91,
    sell_bp_per_100m_cny: 45.45,
  };
  const current: components['schemas']['IntradayReport'] = {
    ...prior,
    request_id: 'new-id',
    cutoff: '14:02',
    windows: {
      '60m': {
        status: 'ready',
        current: { volume_shares: 123e6, missing: [] },
        periods: {},
        samples: {},
      },
    },
    trend: {
      previous_day: '2026-08-07',
      previous_close: 1,
      previous_gap: null,
      half_minutes: 62,
      expansions: [],
      periods: {
        since_open: {
          ...sample,
          start: '09:31',
          open: 1,
          p0: 1,
          prior_minute: null,
          from_previous_pct: 8,
          change_bp: 800,
          buy_gap: '方向成交额为零',
          buy_bp_per_100m_cny: null,
          buy_cny: 0,
        },
        '60m': sample,
        quarter_1: { ...sample, end: '13:17' },
        quarter_2: { ...sample, start: '13:18', end: '13:32' },
        quarter_3: { ...sample, start: '13:33', end: '13:47' },
        quarter_4: { ...sample, start: '13:48' },
      },
      path: [
        { minute: '09:31', high: 1.02, low: 1, close: 1.01, vwap: 1.002 },
        { minute: '13:01', close: 1.08, vwap: 1.045 },
        { minute: '14:02', close: 1.08, vwap: 1.06 },
      ],
    },
  };
  await page.route('**/market/515880/intraday?*', (route) => {
    const date = new URL(route.request().url()).searchParams.get('trade_date');
    return route.fulfill({
      json: {
        symbol,
        trade_date: date,
        gaps: [],
        quotes: [],
        reports: date === day ? [current, prior] : [],
      },
    });
  });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/targets/' + symbol);
  await page.getByText('盘中量价与历史回看', { exact: true }).click();
  await page.getByLabel('交易日', { exact: true }).fill(day);
  const quarters = page.getByRole('region', { name: '最近60分钟四段明细' });
  await expect(quarters.getByRole('row')).toHaveCount(5);
  await expect(quarters).toContainText('13:03–13:17');
  const push = page.getByRole('region', { name: '买卖盘推动能力' });
  await expect(push).toContainText('-90.91');
  await expect(push).toContainText('45.45');
  await expect(push).toContainText('方向成交额为零');
  await page.getByLabel(/核对分钟/).selectOption('09:31');
  await expect(page.getByText(/累计 VWAP 1.00200/)).toBeVisible();
  expect(await page.evaluate(() => document.body.scrollWidth <= window.innerWidth)).toBe(true);
  await page.getByLabel(/本地回看/).selectOption('10:00');
  await expect(page.getByText(/旧版归档未记录/)).toBeVisible();
  await expect(quarters).toHaveCount(0);
  await expect(push).toHaveCount(0);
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
