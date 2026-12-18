import assert from 'node:assert/strict';
import { test } from 'node:test';

import './register-test-typescript.mjs';

globalThis.__APPLICATION_INFO__ = { title: 'Trendfolio', version: '0.1.0' };

const { ApiError, requestJSON, readApiResponse, requestVoid, retryQuery } =
  await import('../src/api/client.ts');

function mockFetch(context, handler) {
  const original = globalThis.fetch;
  globalThis.fetch = handler;
  context.after(() => {
    globalThis.fetch = original;
  });
}

test('requestJSON parses JSON response and sends Accept header', async (context) => {
  let capturedInit;
  mockFetch(context, async (_url, init) => {
    capturedInit = init;
    return new Response(JSON.stringify({ status: 'ok' }), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    });
  });

  const data = await requestJSON('/api/health');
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
    () => requestJSON('/api/v1/research-targets', { method: 'POST', body: {} }),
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

test('requestJSON serializes JSON body and sets Content-Type header', async (context) => {
  let capturedInit;
  mockFetch(context, async (_url, init) => {
    capturedInit = init;
    return new Response(JSON.stringify({ id: 42 }), {
      status: 201,
      headers: { 'Content-Type': 'application/json' },
    });
  });

  const created = await requestJSON('/api/v1/items', { method: 'POST', body: { name: 'demo' } });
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

test('requestJSON rejects empty 204 response with INVALID_JSON', async (context) => {
  mockFetch(context, async () => new Response(null, { status: 204 }));
  await assert.rejects(
    () => requestJSON('/api/v1/items/1', { method: 'DELETE' }),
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
      () =>
        requestJSON('/api/v1/items', {
          method: 'POST',
          body: { a: 1 },
          timeoutSeconds: invalidTimeout,
        }),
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
    () => requestJSON('/api/v1/items', { method: 'POST', body: { name: '' } }),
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
    () => requestJSON('/api/health'),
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
    () => requestJSON('/api/v1/slow', { method: 'POST', body: { a: 1 }, timeoutSeconds: 0.02 }),
    (error) => error instanceof ApiError && error.code === 'TIMEOUT' && error.status === 0,
  );

  const caller = new AbortController();
  const reason = new Error('user cancelled');
  const pending = requestJSON('/api/v1/slow', { signal: caller.signal });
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

  const text = await readApiResponse(
    '/api/v1/agent/messages/stream',
    (response) => response.text(),
    {
      method: 'POST',
      headers: { Accept: 'application/x-ndjson' },
      body: { prompt: 'hi' },
    },
  );
  assert.equal(text, 'line1\nline2\n');
  assert.equal(capturedUrl, '/api/v1/agent/messages/stream');
  assert.equal(capturedInit.headers.get('accept'), 'application/x-ndjson');
  assert.deepEqual(JSON.parse(capturedInit.body), { prompt: 'hi' });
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

const { createStrategy, updateStrategy, setStrategyArchived, resetStrategy, strategyQueries } =
  await import('../src/api/strategies.ts');
const { sendTemporaryMessage } = await import('../src/api/chat.ts');
const { healthQueries } = await import('../src/api/health.ts');
const { generateForecast, prepareMaterials, addResearchTarget } =
  await import('../src/api/research.ts');
const { collectIntraday } = await import('../src/api/intraday.ts');

test('策略写请求区分创建标识与并发版本，归档和恢复保留布尔值', async (context) => {
  const calls = [];
  const saved = { id: 'custom #1', generation: 7, revision: 3 };
  const document = {
    name: '合成',
    description: '测试',
    markdown: '# 第一行\n"正文"',
    symbols: ['515880'],
  };
  const requestId = '11111111-1111-4111-8111-111111111111';
  mockFetch(context, async (url, init) => {
    calls.push([init.method, url, JSON.parse(init.body)]);
    return Response.json({ ...saved, ...document });
  });
  await createStrategy(document, requestId);
  await createStrategy(document, requestId);
  await updateStrategy(saved, document);
  await setStrategyArchived(saved, true);
  await setStrategyArchived(saved, false);
  await resetStrategy(saved);
  const path = '/api/v1/strategies/custom%20%231';
  assert.deepEqual(calls, [
    ['POST', '/api/v1/strategies', { ...document, request_id: requestId }],
    ['POST', '/api/v1/strategies', { ...document, request_id: requestId }],
    ['PUT', path, { ...document, expected_generation: 7 }],
    ['PUT', path + '/archive-state', { expected_generation: 7, archived: true }],
    ['PUT', path + '/archive-state', { expected_generation: 7, archived: false }],
    ['POST', path + '/reset', { expected_generation: 7 }],
  ]);
});

test('策略历史版本与当前详情分开缓存，切换版本可以取消在途查询', async (context) => {
  const current = strategyQueries.detail('id ?');
  const history = strategyQueries.revision('id ?', 2);
  assert.notDeepEqual(history.queryKey, current.queryKey);
  assert.notDeepEqual(history.queryKey, strategyQueries.revision('id ?', 3).queryKey);
  const urls = [];
  mockFetch(context, async (url, init) => {
    urls.push(url);
    if (url.includes('?'))
      return new Promise((_, reject) =>
        init.signal.addEventListener('abort', () => reject(init.signal.reason)),
      );
    return Response.json({ revision: 4 });
  });
  const controller = new AbortController();
  const { signal } = controller;
  assert.deepEqual(await current.queryFn({ signal }), { revision: 4 });
  const pending = history.queryFn({ signal });
  controller.abort();
  await assert.rejects(pending, { name: 'AbortError' });
  assert.deepEqual(urls, ['/api/v1/strategies/id%20%3F', '/api/v1/strategies/id%20%3F?revision=2']);
});

test('临时聊天首次发送省略会话 ID，续聊按原 ID 发送并可停止', async (context) => {
  const calls = [];
  const reply = { conversation_id: '11111111-1111-4111-8111-111111111111', reply: '合成回复' };
  mockFetch(context, async (url, init) => {
    calls.push([url, init.method, JSON.parse(init.body)]);
    if (calls.length === 1) return Response.json(reply);
    return new Promise((_, reject) =>
      init.signal.addEventListener('abort', () => reject(init.signal.reason)),
    );
  });
  const controller = new AbortController();
  const first = await sendTemporaryMessage('你好', undefined, controller.signal);
  assert.deepEqual(first, reply);
  const pending = sendTemporaryMessage('第二句', first.conversation_id, controller.signal);
  controller.abort();
  await assert.rejects(pending, { name: 'AbortError' });
  assert.deepEqual(calls, [
    ['/api/v1/chat/messages', 'POST', { message: '你好' }],
    [
      '/api/v1/chat/messages',
      'POST',
      { message: '第二句', conversation_id: reply.conversation_id },
    ],
  ]);
});

test('健康检查与无令牌探测使用独立缓存，仅未授权表示需要令牌', async (context) => {
  const original = Object.getOwnPropertyDescriptor(globalThis, 'sessionStorage');
  Object.defineProperty(globalThis, 'sessionStorage', {
    configurable: true,
    value: { getItem: () => 'synthetic' },
  });
  context.after(() => {
    if (original) Object.defineProperty(globalThis, 'sessionStorage', original);
    else delete globalThis.sessionStorage;
  });
  const calls = [];
  const replies = [
    Response.json({ status: 'ok' }),
    Response.json({ code: 'UNAUTHORIZED' }, { status: 401 }),
    Response.json({ status: 'ok' }),
    Response.json({ code: 'FAIL' }, { status: 503 }),
  ];
  mockFetch(context, async (url, init) => {
    calls.push([url, init.headers.get('authorization'), init.headers.get('content-type')]);
    return replies.shift();
  });
  assert.notDeepEqual(healthQueries.status.queryKey, healthQueries.tokenRequired.queryKey);
  const params = { signal: new AbortController().signal };
  assert.deepEqual(await healthQueries.status.queryFn(params), { status: 'ok' });
  assert.equal(await healthQueries.tokenRequired.queryFn(params), true);
  assert.equal(await healthQueries.tokenRequired.queryFn(params), false);
  await assert.rejects(healthQueries.tokenRequired.queryFn(params), { status: 503, code: 'FAIL' });
  assert.deepEqual(calls, [
    ['/api/health', 'Bearer synthetic', null],
    ...Array(3).fill(['/api/health', null, null]),
  ]);
});

test('研究接口只序列化一次，保留空截止分钟、false 与预测禁用缓存', async (context) => {
  const calls = [];
  const symbol = '515880';
  const day = '2026-11-27';
  mockFetch(context, async (url, init) => {
    calls.push([url, init.body === undefined ? undefined : JSON.parse(init.body), init.cache]);
    return Response.json({ symbol, trade_date: day });
  });
  await addResearchTarget({ symbol, name: '合成' });
  await prepareMaterials(symbol);
  await collectIntraday(symbol, day, '', false);
  await generateForecast(symbol, 'test+v1');
  assert.deepEqual(calls, [
    ['/api/v1/research-targets', { symbol, name: '合成' }, undefined],
    ['/api/v1/workflow/materials/prepare', { symbol }, undefined],
    [
      '/api/v1/market/515880/intraday/collect',
      { trade_date: day, cutoff: null, refresh: false },
      undefined,
    ],
    ['/api/v1/market/515880/forecast?expected_revision=test%2Bv1', undefined, 'no-store'],
  ]);
});
