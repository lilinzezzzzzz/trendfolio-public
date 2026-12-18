import '../../register-test-typescript.mjs';
globalThis.__APPLICATION_INFO__ = { title: 'Trendfolio', version: '0.1.0' };

export function mockFetch(context, handler) {
  const original = globalThis.fetch;
  globalThis.fetch = handler;
  context.after(() => {
    globalThis.fetch = original;
  });
}
