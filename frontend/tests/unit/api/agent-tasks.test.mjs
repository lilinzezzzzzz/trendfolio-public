import assert from 'node:assert/strict';
import { test } from 'node:test';
import { mockFetch } from './fixtures.mjs';

const { ApiError } = await import('../../../src/api/client.ts');
const {
  subscribeAgentTask,
  readAgentTask,
  cancelAgentTask,
  submitAgentTask,
  lookupAgentTask,
  findActiveConversationTask,
} = await import('../../../src/api/agent/tasks.ts');
const { submitTargetResearch } = await import('../../../src/api/target-research.ts');
const task = {
  task_id: '11111111-1111-4111-8111-111111111111',
  task_scope_id: 'a'.repeat(64),
  conversation_id: null,
  status: 'running',
  created_at: '2026-12-06T08:00:00Z',
  updated_at: '2026-12-06T08:00:01Z',
  cancel_requested: false,
  error_code: null,
  error_message: null,
  last_seq: 2,
};
const state = { type: 'state', seq: 2, task };
const message = { id: 'reply', role: 'assistant', text: '合成预览' };
const preview = { type: 'preview', version: 4, messages: [message] };

function subscribe(events) {
  return subscribeAgentTask({ ...task, last_seq: 1 }, new AbortController().signal, (event) =>
    events.push(event),
  );
}

function eventResponse(events) {
  return new Response(events.map((event) => JSON.stringify(event) + '\n').join(''), {
    headers: { 'Content-Type': 'application/jsonl', 'X-Request-ID': 'synthetic-id' },
  });
}

test('任务流拒绝不完整快照、错误身份、序号和预览，保留协议错误及请求 ID', async (context) => {
  let input;
  mockFetch(context, async () => eventResponse([input]));
  for (input of [
    { type: 'state' },
    { ...state, task: null },
    { ...state, task: { ...task, task_id: '22222222-2222-4222-8222-222222222222' } },
    { ...state, task: { ...task, task_scope_id: 'b'.repeat(64) } },
    { ...state, task: { ...task, status: 'unknown' } },
    { ...state, task: { ...task, cancel_requested: 0 } },
    { ...state, task: { ...task, error_message: {} } },
    { ...state, task: { ...task, created_at: undefined } },
    { ...state, task: { ...task, conversation_id: 'invalid' } },
    { ...state, task: { ...task, updated_at: 'not a timestamp' } },
    { ...state, seq: 3 },
    { ...state, seq: 3, task: { ...task, last_seq: 3 } },
    ...[-1, 0, 2.5, '2', Number.MAX_SAFE_INTEGER + 1].map((seq) => ({
      ...state,
      seq,
      task: { ...task, last_seq: seq },
    })),
    { ...preview, version: -1 },
    { ...preview, version: 0.5 },
    { ...preview, messages: {} },
    { ...preview, messages: [null] },
    { ...preview, messages: [message, { ...message, role: 'system' }] },
    { ...preview, messages: [{ ...message, text: {} }] },
    { ...preview, messages: [{ role: 'assistant', text: '' }] },
  ]) {
    const events = [];
    await assert.rejects(
      subscribe(events),
      (error) =>
        error instanceof ApiError &&
        error.code === 'INVALID_STREAM' &&
        error.requestId === 'synthetic-id',
      JSON.stringify(input),
    );
    assert.deepEqual(events, []);
  }
});

test('任务状态和累积预览分别去重，按订阅游标恢复并接收终态', async (context) => {
  const completed = { ...state, seq: 3, task: { ...task, last_seq: 3, status: 'succeeded' } };
  const next = { ...preview, version: 7, messages: [{ ...message, text: '新预览' }] };
  let requested;
  mockFetch(context, async (url) => {
    requested = url;
    return eventResponse([
      { ...state, seq: 1, task: { ...task, last_seq: 1 } },
      preview,
      state,
      state,
      next,
      preview,
      completed,
    ]);
  });
  const events = [];
  await subscribe(events);
  assert.equal(requested, '/api/v1/agent/tasks/' + task.task_id + '/events?after_seq=1');
  assert.deepEqual(events, [preview, state, next, completed]);
});

test('任务订阅保留网络和认证错误分类，不误报协议错误', async (context) => {
  const events = [];
  let offline = true;
  mockFetch(context, async () => {
    if (offline) throw new TypeError('offline');
    return new Response(JSON.stringify({ code: 'UNAUTHORIZED' }), { status: 401 });
  });
  await assert.rejects(subscribe(events), { code: 'NETWORK_ERROR', status: 0 });
  offline = false;
  await assert.rejects(subscribe(events), { code: 'UNAUTHORIZED', status: 401 });
  assert.deepEqual(events, []);
});

test('任务流只将未完成的末行视为传输中断，保留前面已确认的状态', async (context) => {
  let tail = '{"type":"sta';
  mockFetch(
    context,
    async () =>
      new Response(JSON.stringify(state) + '\n' + tail, {
        headers: { 'Content-Type': 'application/jsonl', 'X-Request-ID': 'truncated' },
      }),
  );
  const events = [];
  await assert.rejects(subscribe(events), { code: 'STREAM_INTERRUPTED', requestId: 'truncated' });
  assert.deepEqual(events, [state]);
  tail += '\n';
  await assert.rejects(subscribe([]), { code: 'INVALID_STREAM' });
});

test('拒绝不存在的日期和同一预览内重复的消息 ID，允许闰日与跨版本更新', async (context) => {
  let frames;
  mockFetch(context, async () => eventResponse(frames));
  for (const stamp of [
    '2026-02-31T12:00:00Z',
    '2025-02-29T12:00:00+08:00',
    '2026-04-31T05:23:00Z',
  ]) {
    frames = [{ ...state, task: { ...task, updated_at: stamp } }];
    await assert.rejects(subscribe([]), { code: 'INVALID_STREAM' });
  }
  frames = [{ ...preview, messages: [message, { ...message, text: '重复' }] }];
  await assert.rejects(subscribe([]), { code: 'INVALID_STREAM' });
  frames = [
    preview,
    { ...preview, version: 6 },
    { ...state, task: { ...task, created_at: '2024-02-29T00:00:00.123456+08:00' } },
  ];
  const events = [];
  await subscribe(events);
  assert.deepEqual(events, frames);
});

test('按 ID 读取和取消只能采用原范围内同一任务的有效快照，序号不得倒退', async (context) => {
  let snapshot;
  mockFetch(context, async () =>
    Response.json(snapshot, { headers: { 'X-Request-ID': 'read-id' } }),
  );
  for (snapshot of [
    null,
    { ...task, task_id: '22222222-2222-4222-8222-222222222222' },
    { ...task, task_scope_id: 'c'.repeat(64) },
    { ...task, last_seq: 1 },
    { ...task, last_seq: '2' },
    { ...task, updated_at: '2026-02-31T00:00:00Z' },
    { ...task, status: 'unknown' },
    { ...task, cancel_requested: undefined },
  ]) {
    for (const action of [readAgentTask, cancelAgentTask]) {
      await assert.rejects(action(task), { code: 'INVALID_TASK_SNAPSHOT', requestId: 'read-id' });
    }
  }
  snapshot = { ...task, last_seq: 5, status: 'cancelled' };
  assert.deepEqual(await readAgentTask(task), snapshot);
  assert.deepEqual(await cancelAgentTask(task), snapshot);
});

test('对话和标的提交、回执查找、活动会话查找共享快照检查，允许新任务 ID', async (context) => {
  const receipt = {
    task_scope_id: task.task_scope_id,
    client_request_id: '22222222-2222-4222-8222-222222222222',
  };
  const conversation = '33333333-3333-4333-8333-333333333333';
  const submit = () => submitAgentTask({ ...receipt, message: '合成' });
  const research = () =>
    submitTargetResearch(
      '588710',
      { ...receipt, context_version: 'a'.repeat(64) },
      new AbortController().signal,
    );
  const lookup = () => lookupAgentTask(receipt);
  const active = () => findActiveConversationTask(conversation, receipt.task_scope_id);
  let snapshot;
  mockFetch(context, async (url) =>
    Response.json(url.includes('?') ? { tasks: [snapshot], next_cursor: null } : snapshot),
  );
  for (snapshot of [
    { ...task, task_scope_id: 'd'.repeat(64) },
    { ...task, created_at: null },
    null,
  ]) {
    for (const action of [submit, research, lookup, active]) {
      await assert.rejects(action(), { code: 'INVALID_TASK_SNAPSHOT' });
    }
  }
  snapshot = task;
  for (const action of [submit, research, lookup]) assert.deepEqual(await action(), task);
  await assert.rejects(active(), { code: 'INVALID_TASK_SNAPSHOT' });
  snapshot = { ...task, conversation_id: conversation };
  assert.deepEqual(await active(), snapshot);
});

test('按回执回查时同时校验已有会话，查询参数只包含原始回执', async (context) => {
  const conversation = '22222222-2222-4222-8222-222222222222';
  const receipt = { task_scope_id: task.task_scope_id, client_request_id: task.task_id };
  let snapshot = task;
  let query;
  mockFetch(context, async (url) => {
    query = Object.fromEntries(new URL(url, 'http://localhost').searchParams);
    return Response.json({ tasks: [snapshot], next_cursor: null });
  });
  await assert.rejects(lookupAgentTask(receipt, undefined, conversation), {
    code: 'INVALID_TASK_SNAPSHOT',
  });
  snapshot = { ...task, conversation_id: conversation };
  assert.deepEqual(await lookupAgentTask(receipt, undefined, conversation), snapshot);
  assert.deepEqual(query, receipt);
});

test('新任务可绑定原生会话，同一条订阅后续状态不能更换或丢失已绑定的会话', async (context) => {
  const a = '22222222-2222-4222-8222-222222222222';
  const b = '33333333-3333-4333-8333-333333333333';
  const bound = { ...state, task: { ...task, conversation_id: a } };
  let next;
  mockFetch(context, async () =>
    eventResponse([
      bound,
      {
        type: 'state',
        seq: 3,
        task: { ...task, last_seq: 3, conversation_id: next, status: 'succeeded' },
      },
    ]),
  );
  for (next of [null, b]) {
    const received = [];
    await assert.rejects(subscribe(received), { code: 'INVALID_STREAM' });
    assert.deepEqual(received, [bound]);
  }
  next = a;
  const received = [];
  await subscribe(received);
  assert.equal(received.at(-1).task.status, 'succeeded');
});
