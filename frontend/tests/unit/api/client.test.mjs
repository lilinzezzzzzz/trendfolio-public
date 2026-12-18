import assert from 'node:assert/strict';
import { test } from 'node:test';
import { mockFetch } from './fixtures.mjs';

const { ApiError, requestJSON, readApiResponse, requestVoid, retryQuery } =
  await import('../../../src/api/client.ts');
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
