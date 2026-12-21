import type { Page, APIRequestContext } from '@playwright/test';
import { scope } from './agent-connection';
import { taskSnapshot } from './agent-tasks';
import type { components } from '@/types/api.generated';

const completedAt = '2026-06-08T02:00:00Z';

interface ResearchOptions {
  noteExportPending?: boolean;
  hithink?: components['schemas']['HithinkSummary'] | null;
}

function researchResult(
  snapshot: components['schemas']['ResearchSnapshot'],
  { noteExportPending = false, hithink = null }: ResearchOptions,
): components['schemas']['TargetResearchResult'] {
  const scenario: components['schemas']['ForecastScenario'] = {
    direction: 'flat',
    condition: '合成条件',
    outlook: '合成判断',
    invalidation: '合成失效条件',
    supporting_evidence: [{ ref: 'indicators', observation: '合成支持证据' }],
    opposing_evidence: [{ ref: 'indicators', observation: '合成反向证据' }],
  };
  return {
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
}
export async function openCompletedResearch(
  page: Page,
  request: APIRequestContext,
  options: ResearchOptions = {},
) {
  const taskId = '11111111-1111-4111-8111-111111111111';
  const requestId = '22222222-2222-4222-8222-222222222222';
  const conversationId = '33333333-3333-4333-8333-333333333333';
  const targetRoute = '/targets/515880';
  const marketRoute = '/api/v1/market/515880/research';
  const snapshot: components['schemas']['ResearchSnapshot'] = await (
    await request.get(marketRoute)
  ).json();
  const task = taskSnapshot({
    task_id: taskId,
    task_scope_id: scope,
    conversation_id: conversationId,
    status: 'succeeded',
    created_at: completedAt,
    last_seq: 3,
  });
  const result = researchResult(snapshot, options);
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
