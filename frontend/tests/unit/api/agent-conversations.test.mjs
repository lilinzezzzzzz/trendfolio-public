import assert from 'node:assert/strict';
import { test } from 'node:test';
import { QueryClient } from '@tanstack/react-query';
import { mockFetch } from './fixtures.mjs';

const { ApiError } = await import('../../../src/api/client.ts');
const { agentConnection, saveAgentSelection } =
  await import('../../../src/api/agent/connection.ts');
const { listAgentConversations, readAgentConversation, streamAgentMessage } =
  await import('../../../src/api/agent/conversations.ts');
const { agentKeys, invalidateAgentConversations } = await import('../../../src/api/agent/cache.ts');

test('选择连接、会话分页和历史读取保留路径、游标编码和请求体', async (context) => {
  const calls = [];
  mockFetch(context, async (url, init) => {
    calls.push([init.method, url, init.body && JSON.parse(init.body)]);
    return Response.json({});
  });
  await agentConnection.queryFn({ signal: new AbortController().signal });
  await saveAgentSelection('codex');
  await saveAgentSelection(null);
  await listAgentConversations(null);
  await listAgentConversations('next +/?');
  await readAgentConversation('a/b', null);
  await readAgentConversation('a/b', 'next +/?');
  assert.deepEqual(calls, [
    ['GET', '/api/v1/agent/connection', undefined],
    ['PUT', '/api/v1/agent/connection', { harness: 'codex' }],
    ['PUT', '/api/v1/agent/connection', { harness: null }],
    ['GET', '/api/v1/agent/conversations', undefined],
    ['GET', '/api/v1/agent/conversations?cursor=next+%2B%2F%3F', undefined],
    ['GET', '/api/v1/agent/conversations/a%2Fb', undefined],
    ['GET', '/api/v1/agent/conversations/a%2Fb?cursor=next+%2B%2F%3F', undefined],
  ]);
});

test('旧会话流保留增量、完整消息和结束 ID，任务事件、半行中断及服务端错误分开处理', async (context) => {
  const delta = { type: 'delta', message_id: '1', text: '合成' };
  const message = { type: 'message', message: { id: '1', role: 'assistant', text: '合成回复' } };
  const line = (event) => JSON.stringify(event) + '\n';
  let body = line(delta) + line(message) + line({ type: 'completed', conversation_id: 'a' });
  mockFetch(context, async (url, init) => {
    assert.equal(url, '/api/v1/agent/messages/stream');
    assert.equal(init.headers.get('Accept'), 'application/jsonl');
    assert.deepEqual(JSON.parse(init.body), { message: '测试' });
    return new Response(body, {
      headers: { 'Content-Type': 'application/jsonl; charset=utf-8', 'X-Request-ID': 'synthetic' },
    });
  });
  const updates = [];
  const send = () =>
    streamAgentMessage({ message: '测试' }, new AbortController().signal, (event) =>
      updates.push(event),
    );
  assert.equal(await send(), 'a');
  for (const [input, code, status] of [
    [line({ type: 'preview', version: 1, messages: [] }), 'INVALID_STREAM', 200],
    ['{"type":"completed"', 'STREAM_INTERRUPTED', 200],
    [
      line({ type: 'error', code: 'CHAT_BUSY', status_code: 409, message: '占用' }),
      'CHAT_BUSY',
      409,
    ],
  ]) {
    body = input;
    await assert.rejects(
      send(),
      (error) =>
        error instanceof ApiError &&
        error.code === code &&
        error.status === status &&
        error.requestId === 'synthetic',
    );
  }
  assert.deepEqual(updates, [delta, message]);
});

test('详情键按连接范围隔离，刷新同一会话的全部范围和列表，保留其他会话、连接和研究结果', () => {
  const cache = new QueryClient();
  const list = agentKeys.conversations;
  const a = agentKeys.conversation('a', 'scope-a');
  const b = agentKeys.conversation('a', 'scope-b');
  const legacy = agentKeys.conversation('a', null);
  const untouched = [
    agentKeys.conversation('b', 'scope-a'),
    agentKeys.conversation(undefined, null),
    agentConnection.queryKey,
    ['target-research-result', '515880', 'scope-a', 'task'],
  ];
  const keys = [list, a, b, legacy, ...untouched];
  keys.forEach((key, index) => cache.setQueryData(key, index));
  assert.equal(cache.getQueryCache().getAll().length, keys.length);
  invalidateAgentConversations(cache, 'a');
  for (const key of [list, a, b, legacy])
    assert.equal(cache.getQueryState(key).isInvalidated, true);
  for (const key of untouched) assert.equal(cache.getQueryState(key).isInvalidated, false);
  keys.forEach((key, index) => assert.equal(cache.getQueryData(key), index));
  cache.clear();
});

test('项目聊天未取得原生 ID 时只刷新会话列表', () => {
  const cache = new QueryClient();
  const detail = agentKeys.conversation('a', null);
  cache.setQueryData(agentKeys.conversations, []);
  cache.setQueryData(detail, {});
  invalidateAgentConversations(cache);
  assert.equal(cache.getQueryState(agentKeys.conversations).isInvalidated, true);
  assert.equal(cache.getQueryState(detail).isInvalidated, false);
  cache.clear();
});
