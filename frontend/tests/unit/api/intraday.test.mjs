import assert from 'node:assert/strict';
import { test } from 'node:test';
import { QueryClient, QueryObserver } from '@tanstack/react-query';
import './fixtures.mjs';
const { intradayArchiveQuery, refreshIntradayArchive } =
  await import('../../../src/api/intraday.ts');
const { beijingDay, defaultCutoff, expiresAt, exactQuote } =
  await import('../../../src/features/trends/intraday/intraday-session.ts');
const day = '2026-08-10';
test('北京时间跨日、历史默认与完整分钟边界', () => {
  assert.equal(beijingDay(new Date('2026-08-09T16:00Z')), day);
  assert.equal(defaultCutoff(day, day, '10:00'), '');
  assert.equal(defaultCutoff(day, '2026-08-11'), '14:57');
  assert.equal(defaultCutoff(day, '2026-08-11', '10:00'), '10:00');
  for (const [minute, utc] of [
    ['09:31', '01:32'],
    ['11:29', '03:30'],
    ['11:30', '05:01'],
    ['13:01', '05:02'],
    ['14:56', '06:57'],
  ]) {
    assert.equal(expiresAt(day, minute), Date.parse(day + 'T' + utc + 'Z'));
  }
  assert.equal(expiresAt(day, '14:57'), null);
  for (const [seconds, expected] of [
    ['00', true],
    ['00.000', true],
    ['00.000001', false],
    ['09', false],
  ]) {
    assert.equal(exactQuote(day + 'T10:15:' + seconds + '+08:00', '10:15'), expected);
  }
});
test('写后取消首次读取，迟到结果不能覆盖新归档，也不影响其他日期或标的', async (t) => {
  const cache = new QueryClient();
  t.after(() => cache.clear());
  const options = intradayArchiveQuery('515880', day);
  const others = [
    intradayArchiveQuery('588170', day),
    intradayArchiveQuery('515880', '2026-08-11'),
  ];
  for (const other of others) cache.setQueryData(other.queryKey, 'other');
  const first = Promise.withResolvers();
  let reads = 0;
  const observer = new QueryObserver(cache, {
    ...options,
    queryFn: () => (++reads === 1 ? first.promise : Promise.resolve('new')),
  });
  const unsubscribe = observer.subscribe(() => {});
  t.after(unsubscribe);
  await refreshIntradayArchive(cache, '515880', day);
  first.resolve('old');
  await first.promise;
  assert.equal(reads, 2);
  assert.equal(cache.getQueryData(options.queryKey), 'new');
  for (const other of others)
    assert.equal(cache.getQueryState(other.queryKey).isInvalidated, false);
});
