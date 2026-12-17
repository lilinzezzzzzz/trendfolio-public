import assert from 'node:assert/strict';
import { registerHooks } from 'node:module';
import { test } from 'node:test';

registerHooks({
  resolve(specifier, context, next) {
    if (specifier.startsWith('@/api/'))
      return next(new URL(`../src/${specifier.slice(2)}.ts`, import.meta.url).href, context);
    if (
      context.parentURL?.endsWith('.ts') &&
      specifier.startsWith('.') &&
      !specifier.endsWith('.ts')
    ) {
      return next(`${specifier}.ts`, context);
    }
    return next(specifier, context);
  },
});

globalThis.__APPLICATION_INFO__ = { title: 'Trendfolio', version: '0.1.0' };

const { ApiError, api, getJSON, readApiResponse, requestVoid, retryQuery, sendJSON } =
  await import('../src/api/client.ts');

function mockFetch(context, handler) {
  const original = globalThis.fetch;
  globalThis.fetch = handler;
  context.after(() => {
    globalThis.fetch = original;
  });
}

test('getJSON parses JSON response and sends Accept header', async (context) => {
  let capturedInit;
  mockFetch(context, async (_url, init) => {
    capturedInit = init;
    return new Response(JSON.stringify({ status: 'ok' }), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    });
  });

  const data = await getJSON('/api/health');
  assert.deepEqual(data, { status: 'ok' });
  assert.equal(capturedInit.method, 'GET');
  assert.equal(capturedInit.headers.get('accept'), 'application/json');
});

test('api helper preserves /api/v1 prefix and parses request_id/details on errors', async (context) => {
  let capturedUrl;
  mockFetch(context, async (url) => {
    capturedUrl = url;
    return new Response(
      JSON.stringify({
        code: 'VALIDATION_ERROR',
        message: '请求参数无效',
        details: [{ field: 'body.symbol', message: '不能为空' }],
        request_id: 'req-123',
      }),
      { status: 422, headers: { 'Content-Type': 'application/json' } },
    );
  });

  await assert.rejects(
    () => api('/research-targets', { method: 'POST', body: JSON.stringify({}) }),
    (error) => {
      assert.ok(error instanceof ApiError);
      assert.equal(error.status, 422);
      assert.equal(error.code, 'VALIDATION_ERROR');
      assert.equal(error.requestId, 'req-123');
      assert.deepEqual(error.details, [{ field: 'body.symbol', message: '不能为空' }]);
      return true;
    },
  );
  assert.equal(capturedUrl, '/api/v1/research-targets');
});

test('sendJSON serializes JSON body and sets Content-Type header', async (context) => {
  let capturedInit;
  mockFetch(context, async (_url, init) => {
    capturedInit = init;
    return new Response(JSON.stringify({ id: 42 }), {
      status: 201,
      headers: { 'Content-Type': 'application/json' },
    });
  });

  const created = await sendJSON('/api/v1/items', 'POST', { name: 'demo' });
  assert.deepEqual(created, { id: 42 });
  assert.equal(capturedInit.method, 'POST');
  assert.equal(capturedInit.headers.get('content-type'), 'application/json');
  assert.equal(capturedInit.body, JSON.stringify({ name: 'demo' }));
});

test('requestVoid accepts 204 No Content and serializes JSON body when provided', async (context) => {
  let capturedInit;
  mockFetch(context, async (_url, init) => {
    capturedInit = init;
    return new Response(null, { status: 204 });
  });
  const result = await requestVoid('/api/v1/items/1', {
    method: 'POST',
    body: { archive: true },
  });
  assert.equal(result, undefined);
  assert.equal(capturedInit.method, 'POST');
  assert.equal(capturedInit.headers.get('content-type'), 'application/json');
  assert.equal(capturedInit.body, JSON.stringify({ archive: true }));
});

test('sendJSON rejects empty 204 response with INVALID_JSON', async (context) => {
  mockFetch(context, async () => new Response(null, { status: 204 }));
  await assert.rejects(
    () => sendJSON('/api/v1/items/1', 'DELETE'),
    (error) => error instanceof ApiError && error.status === 204 && error.code === 'INVALID_JSON',
  );
});

for (const invalidTimeout of [0, -1, Number.NaN, Number.POSITIVE_INFINITY]) {
  test(`rejects invalid timeoutSeconds=${invalidTimeout} before calling fetch`, async (context) => {
    let called = false;
    mockFetch(context, async () => {
      called = true;
      return new Response('{}', { status: 200 });
    });
    await assert.rejects(
      () => sendJSON('/api/v1/items', 'POST', { a: 1 }, { timeoutSeconds: invalidTimeout }),
      (error) => error instanceof RangeError,
    );
    assert.equal(called, false);
  });
}

test('parses 422 validation details and falls back to traceparent header', async (context) => {
  mockFetch(
    context,
    async () =>
      new Response(
        JSON.stringify({
          code: 'VALIDATION_ERROR',
          message: '请求参数无效',
          details: [{ field: 'body.name', message: '不能为空' }],
          trace_id: '4bf92f3577b34da6a3ce929d0e0e4736',
        }),
        { status: 422, headers: { 'Content-Type': 'application/json' } },
      ),
  );

  await assert.rejects(
    () => sendJSON('/api/v1/items', 'POST', { name: '' }),
    (error) => {
      assert.ok(error instanceof ApiError);
      assert.equal(error.status, 422);
      assert.equal(error.code, 'VALIDATION_ERROR');
      assert.equal(error.traceId, '4bf92f3577b34da6a3ce929d0e0e4736');
      assert.deepEqual(error.details, [{ field: 'body.name', message: '不能为空' }]);
      return true;
    },
  );

  mockFetch(
    context,
    async () =>
      new Response('Bad Gateway', {
        status: 502,
        headers: {
          traceparent: '00-0123456789abcdef0123456789abcdef-00f067aa0ba902b7-00',
        },
      }),
  );

  await assert.rejects(
    () => getJSON('/api/health'),
    (error) => {
      assert.ok(error instanceof ApiError);
      assert.equal(error.status, 502);
      assert.equal(error.code, 'HTTP_ERROR');
      assert.equal(error.traceId, '0123456789abcdef0123456789abcdef');
      assert.deepEqual(error.details, []);
      return true;
    },
  );
});

test('distinguishes timeout from caller AbortSignal cancellation', async (context) => {
  mockFetch(
    context,
    (_url, init) =>
      new Promise((_resolve, reject) => {
        init.signal.addEventListener('abort', () =>
          reject(init.signal.reason ?? new Error('aborted')),
        );
      }),
  );

  await assert.rejects(
    () => sendJSON('/api/v1/slow', 'POST', { a: 1 }, { timeoutSeconds: 0.02 }),
    (error) => error instanceof ApiError && error.code === 'TIMEOUT' && error.status === 0,
  );

  const caller = new AbortController();
  const reason = new Error('user cancelled');
  const pending = getJSON('/api/v1/slow', caller.signal);
  caller.abort(reason);
  await assert.rejects(
    () => pending,
    (error) => error === reason,
  );
});

test('readApiResponse preserves custom Accept header and /api/v1 prefix', async (context) => {
  let capturedUrl;
  let capturedInit;
  mockFetch(context, async (url, init) => {
    capturedUrl = url;
    capturedInit = init;
    return new Response('line1\nline2\n', { status: 200 });
  });

  const text = await readApiResponse('/agent/messages/stream', (response) => response.text(), {
    method: 'POST',
    headers: { Accept: 'application/x-ndjson' },
    body: JSON.stringify({ prompt: 'hi' }),
  });
  assert.equal(text, 'line1\nline2\n');
  assert.equal(capturedUrl, '/api/v1/agent/messages/stream');
  assert.equal(capturedInit.headers.get('accept'), 'application/x-ndjson');
  assert.equal(capturedInit.headers.get('content-type'), 'application/json');
});

test('retryQuery retries network and 5xx ApiError within configured attempts', () => {
  assert.equal(retryQuery(0, new ApiError('timeout', 0, 'TIMEOUT')), true);
  assert.equal(retryQuery(0, new ApiError('server error', 503, 'DATABASE_BUSY')), true);
  assert.equal(retryQuery(0, new ApiError('bad request', 400, 'BAD_REQUEST')), false);
  assert.equal(retryQuery(1, new ApiError('server error', 503, 'DATABASE_BUSY')), false);
});

const {
  subscribeAgentTask,
  readAgentTask,
  cancelAgentTask,
  submitAgentTask,
  lookupAgentTask,
  findActiveConversationTask,
} = await import('../src/api/agent.ts');
const { submitTargetResearch } = await import('../src/api/research.ts');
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
