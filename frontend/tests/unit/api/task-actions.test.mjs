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
