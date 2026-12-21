import assert from 'node:assert/strict';
import { test } from 'node:test';
import './fixtures.mjs';
const { receiptActions, taskActions } =
  await import('../../../src/features/agent-tasks/task-actions.ts');
const scope = 'a'.repeat(64);
const receipt = { task_scope_id: scope, client_request_id: 'original' };
const pending = {
  scope,
  receipt,
  pendingReceipt: receipt,
  verified: true,
  submissionEnabled: true,
  hasTask: false,
  hasReference: false,
  restoring: false,
  submitting: false,
};
test('回查需要同范围，重试还需要原提交及提交权限', () => {
  assert.equal(receiptActions(pending).canRetry, true);
  for (const change of [
    { pendingReceipt: undefined },
    { pendingReceipt: { ...receipt, client_request_id: 'other' } },
    { submissionEnabled: false },
    { receipt: null, hasReference: true },
  ]) {
    const actions = receiptActions({ ...pending, ...change });
    assert.equal(actions.canLookup, true);
    assert.equal(actions.canRetry, false);
  }
  for (const scope of [null, 'b'.repeat(64)]) {
    const actions = receiptActions({ ...pending, scope });
    assert.equal(actions.canLookup, false);
    assert.equal(actions.canRetry, false);
    assert.equal(actions.canClearReceipt, true);
  }
});
test('提交、回查或绑定任务期间不能重复操作回执', () => {
  for (const change of [
    { submitting: true },
    { restoring: true },
    { hasTask: true },
    { receipt: null },
  ]) {
    const actions = receiptActions({ ...pending, ...change });
    assert.equal(actions.canLookup || actions.canRetry || actions.canClearReceipt, false);
  }
});
test('仅当前范围的活动任务允许取消，取消后仍可恢复中断的事件流', () => {
  for (const status of ['queued', 'running']) {
    const task = { status, task_scope_id: scope, cancel_requested: false };
    assert.deepEqual(taskActions(task, scope, false, false), {
      canCancel: true,
      canResumeStream: false,
    });
    assert.equal(taskActions(task, scope, true, false).canCancel, false);
    assert.deepEqual(taskActions({ ...task, cancel_requested: true }, scope, false, true), {
      canCancel: false,
      canResumeStream: true,
    });
    for (const other of [null, 'other'])
      assert.deepEqual(taskActions(task, other, false, true), {
        canCancel: false,
        canResumeStream: false,
      });
  }
  for (const status of ['cancelled', 'failed', 'succeeded'])
    assert.deepEqual(taskActions({ status, task_scope_id: scope }, scope, false, true), {
      canCancel: false,
      canResumeStream: false,
    });
});

test('范围尚未核验时只允许处理本地回执', () => {
  const actions = receiptActions({ ...pending, verified: false });
  assert.equal(actions.canClearReceipt, true);
  assert.equal(actions.canRetry, false);
  assert.equal(actions.canLookup, false);
  assert.equal(actions.scopeChanged, false);
});

test('连接失效和核验错误均阻止使用缓存权限，普通后台刷新保留已确认范围', async (t) => {
  const { QueryClient } = await import('@tanstack/react-query');
  const { agentConnection } = await import('../../../src/api/agent/connection.ts');
  const { taskAccess } = await import('../../../src/features/agent-tasks/use-task-access.ts');
  const cache = new QueryClient();
  t.after(() => cache.clear());
  const queryKey = agentConnection.queryKey;
  const valid = { task_scope_id: scope, task_submission_enabled: true, harness: 'codex' };
  cache.setQueryData(queryKey, valid);
  assert.equal(taskAccess(cache, 'other'), 'blocked');
  const wait = Promise.withResolvers();
  const refresh = cache.fetchQuery({ queryKey, queryFn: () => wait.promise });
  assert.equal(taskAccess(cache, scope), 'tasks');
  wait.resolve(valid);
  await refresh;
  await cache.invalidateQueries({ queryKey, refetchType: 'none' });
  assert.equal(taskAccess(cache, scope), 'blocked');
  await assert.rejects(
    cache.fetchQuery({
      queryKey,
      queryFn: async () => {
        throw new Error('模拟失败');
      },
    }),
  );
  assert.deepEqual(cache.getQueryData(queryKey), valid);
  assert.equal(taskAccess(cache, scope), 'blocked');
  cache.setQueryData(queryKey, valid);
  assert.equal(taskAccess(cache, scope), 'tasks');
});
