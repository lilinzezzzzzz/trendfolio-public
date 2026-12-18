import assert from 'node:assert/strict';
import { test } from 'node:test';
import { mockFetch } from './fixtures.mjs';

const { createStrategy, updateStrategy, setStrategyArchived, resetStrategy, strategyQueries } =
  await import('../../../src/api/strategies.ts');
const { sendTemporaryMessage } = await import('../../../src/api/chat.ts');
const { healthQueries } = await import('../../../src/api/health.ts');
const { generateForecast, prepareMaterials, addResearchTarget } =
  await import('../../../src/api/research.ts');
const { collectIntraday } = await import('../../../src/api/intraday.ts');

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
