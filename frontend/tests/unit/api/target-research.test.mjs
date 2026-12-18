import assert from 'node:assert/strict';
import { test } from 'node:test';
import { mockFetch } from './fixtures.mjs';

const {
  prepareTargetResearch,
  submitTargetResearch,
  targetResearchResultQuery,
  archiveTargetResearch,
} = await import('../../../src/api/target-research.ts');

const task = {
  task_id: '11111111-1111-4111-8111-111111111111',
  task_scope_id: 'a'.repeat(64),
};
test('标的研究独立使用准备、任务、结果和归档路径，仅修复导出时携带标志', async (context) => {
  const calls = [];
  mockFetch(context, async (url, init) => {
    calls.push([init.method, url, init.body && JSON.parse(init.body)]);
    if (url.endsWith('/tasks'))
      return Response.json({
        ...task,
        status: 'queued',
        conversation_id: null,
        last_seq: 1,
        created_at: '2026-12-01T00:00:00Z',
        updated_at: '2026-12-01T00:00:00Z',
        error_code: null,
        error_message: null,
        cancel_requested: false,
      });
    return Response.json({});
  });
  const symbol = '515880';
  const input = {
    task_scope_id: task.task_scope_id,
    client_request_id: '22222222-2222-4222-8222-222222222222',
    context_version: 'b'.repeat(64),
  };
  const { signal } = new AbortController();
  await prepareTargetResearch(symbol);
  await submitTargetResearch(symbol, input, signal);
  await targetResearchResultQuery(symbol, task).queryFn({ signal });
  await archiveTargetResearch(symbol, task.task_id);
  await archiveTargetResearch(symbol, task.task_id, true);
  const path = '/api/v1/market/515880/agent-research';
  assert.deepEqual(calls, [
    ['POST', path + '/prepare', undefined],
    ['POST', path + '/tasks', input],
    ['GET', path + '/tasks/' + task.task_id + '/result', undefined],
    ['POST', path + '/tasks/' + task.task_id + '/archive', undefined],
    ['POST', path + '/tasks/' + task.task_id + '/archive?repair_export=true', undefined],
  ]);
});

test('冻结结果按标的、任务范围和任务 ID 区分，读取可取消', async (context) => {
  const result = targetResearchResultQuery('515880', task);
  for (const other of [
    targetResearchResultQuery('588170', task),
    targetResearchResultQuery('515880', { ...task, task_scope_id: 'b'.repeat(64) }),
    targetResearchResultQuery('515880', { ...task, task_id: 'other' }),
  ])
    assert.notDeepEqual(result.queryKey, other.queryKey);
  mockFetch(
    context,
    (_url, init) =>
      new Promise((_, reject) =>
        init.signal.addEventListener('abort', () => reject(init.signal.reason)),
      ),
  );
  const controller = new AbortController();
  const pending = result.queryFn({ signal: controller.signal });
  controller.abort();
  await assert.rejects(pending, { name: 'AbortError' });
});
