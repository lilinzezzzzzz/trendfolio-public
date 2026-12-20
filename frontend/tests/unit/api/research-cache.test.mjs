import assert from 'node:assert/strict';
import { test } from 'node:test';
import { QueryClient, QueryObserver } from '@tanstack/react-query';
import './fixtures.mjs';

const { researchKeys: keys } = await import('../../../src/api/research.ts');
const { refreshResearchScope, reconcileMaterialUpdate } =
  await import('../../../src/api/research-cache.ts');
const { targetResearchResultQuery } = await import('../../../src/api/target-research.ts');

const a = '515880';
const b = '588170';
const targets = [a, b].map((symbol) => ({ symbol, name: '合成' + symbol }));
const inventory = {
  scope_revision: 'scope-1',
  collection_revisions: { [a]: 'first', [b]: 'first' },
  checked_at: '2026-12-01T10:00:00+08:00',
  expected_session: '2026-11-30',
  calendar_source: 'synthetic',
  calendar_warning: null,
  materials: targets.map((target) => ({ ...target, revision: 1, state: 'reusable', reasons: [] })),
};
const frozen = targetResearchResultQuery(a, {
  task_scope_id: 'a'.repeat(64),
  task_id: 'task',
}).queryKey;

function fixture(context) {
  const cache = new QueryClient({
    defaultOptions: { queries: { staleTime: Infinity, retry: false } },
  });
  context.after(() => cache.clear());
  cache.setQueryData(keys.targets, targets);
  cache.setQueryData(keys.materials, inventory);
  for (const code of [a, b]) {
    cache.setQueryData(keys.snapshot(code), { symbol: code });
    cache.setQueryData(keys.syncRunsFor(code), []);
  }
  cache.setQueryData(frozen, { archived_note_id: 'note' });
  const before = cache.getQueryState(keys.materials);
  const update = (changes = {}, errors = []) =>
    reconcileMaterialUpdate(cache, a, before, {
      inventory: { ...inventory, ...changes },
      collection: { errors },
    });
  const invalidated = (key) => cache.getQueryState(key).isInvalidated;
  return { cache, before, update, invalidated };
}

test('更新一个标的复用完整库存，仅刷新该标的的趋势和采集记录', async (context) => {
  const { cache, update, invalidated } = fixture(context);
  const materials = [{ ...inventory.materials[0], revision: 2 }, inventory.materials[1]];
  await update({ materials });
  assert.deepEqual(cache.getQueryData(keys.materials).materials, materials);
  assert.equal(invalidated(keys.snapshot(a)), true);
  assert.equal(invalidated(keys.syncRunsFor(a)), true);
  for (const key of [keys.targets, keys.materials, keys.snapshot(b), keys.syncRunsFor(b), frozen])
    assert.equal(invalidated(key), false);
});

test('增删标的改变全局预测版本，刷新所有快照，不波及其他标的采集记录和冻结结果', async (context) => {
  const { cache, invalidated } = fixture(context);
  await refreshResearchScope(cache, a);
  for (const key of [
    keys.targets,
    keys.materials,
    keys.snapshot(a),
    keys.snapshot(b),
    keys.syncRunsFor(a),
  ])
    assert.equal(invalidated(key), true);
  for (const key of [keys.syncRunsFor(b), frozen]) assert.equal(invalidated(key), false);
});

test('共享日历、日期或最近应完成交易日变化时重新核实所有趋势，不刷新其他采集记录', async (context) => {
  for (const changes of [
    { calendar_source: 'new' },
    { calendar_warning: 'warning' },
    { checked_at: '2026-12-02T10:00:00+08:00' },
    { expected_session: '2026-12-01' },
  ]) {
    const { update, invalidated } = fixture(context);
    await update(changes);
    assert.equal(invalidated(keys.snapshot(b)), true);
    assert.equal(invalidated(keys.syncRunsFor(b)), false);
    assert.equal(invalidated(keys.targets), false);
    assert.equal(invalidated(frozen), false);
  }
});

test('清单包含另一标的的新行情修订时也刷新其快照和记录', async (context) => {
  const { update, invalidated } = fixture(context);
  await update({ materials: [inventory.materials[0], { ...inventory.materials[1], revision: 2 }] });
  assert.equal(invalidated(keys.snapshot(b)), true);
  assert.equal(invalidated(keys.syncRunsFor(b)), true);
});

test('其他标的的行情版本未变但出现采集失败时，同步其资料和记录', async (context) => {
  const { update, invalidated } = fixture(context);
  const limited = { ...inventory.materials[1], state: 'needs_fetch', reasons: ['合成采集失败'] };
  await update({
    materials: [inventory.materials[0], limited],
    collection_revisions: { ...inventory.collection_revisions, [b]: 'failed' },
  });
  assert.equal(invalidated(keys.snapshot(b)), true);
  assert.equal(invalidated(keys.syncRunsFor(b)), true);
  assert.equal(invalidated(frozen), false);
});

test('采集部分失败时重新读取库存和本标的数据，HTTP 失败或观察范围变化时重新核对列表', async (context) => {
  const partial = fixture(context);
  await partial.update({}, ['合成采集失败']);
  for (const key of [keys.materials, keys.snapshot(a), keys.syncRunsFor(a)])
    assert.equal(partial.invalidated(key), true);
  assert.equal(partial.invalidated(keys.snapshot(b)), false);
  for (const result of [
    undefined,
    {
      inventory: { ...inventory, materials: [inventory.materials[1]] },
      collection: { errors: [] },
    },
  ]) {
    const { cache, before, invalidated } = fixture(context);
    await reconcileMaterialUpdate(cache, a, before, result);
    for (const key of [
      keys.targets,
      keys.materials,
      keys.snapshot(a),
      keys.snapshot(b),
      keys.syncRunsFor(a),
    ])
      assert.equal(invalidated(key), true);
    for (const key of [keys.syncRunsFor(b), frozen]) assert.equal(invalidated(key), false);
    assert.deepEqual(cache.getQueryData(keys.materials), inventory);
  }
});

test('并发更新的迟到响应不能覆盖另一标的已写入的新库存', async (context) => {
  const { cache, before, update, invalidated } = fixture(context);
  const fresh = {
    ...inventory,
    materials: [inventory.materials[0], { ...inventory.materials[1], revision: 3 }],
  };
  await reconcileMaterialUpdate(cache, b, before, { inventory: fresh, collection: { errors: [] } });
  await update();
  assert.deepEqual(cache.getQueryData(keys.materials), fresh);
  assert.equal(invalidated(keys.materials), true);
  assert.equal(invalidated(keys.snapshot(a)), true);
  assert.equal(invalidated(frozen), false);
});

for (const [label, queryKey] of [
  ['趋势', keys.snapshot(a)],
  ['库存', keys.materials],
]) {
  test(`写入前发出的首次${label}请求即使迟到也不能覆盖更新后的结果`, async (context) => {
    const { cache } = fixture(context);
    cache.removeQueries({ queryKey });
    const old = Promise.withResolvers();
    const signals = [];
    const observer = new QueryObserver(cache, {
      queryKey,
      queryFn: ({ signal }) => {
        signals.push(signal);
        return signals.length === 1 ? old.promise : 'new';
      },
    });
    const stop = observer.subscribe(() => {});
    context.after(stop);
    assert.equal(signals.length, 1);
    const settled = reconcileMaterialUpdate(cache, a, cache.getQueryState(keys.materials), {
      inventory,
      collection: { errors: [] },
    });
    assert.equal(signals[0].aborted, true);
    await settled;
    old.resolve('old');
    await old.promise;
    assert.equal(signals.length, 2);
    assert.equal(cache.getQueryData(queryKey), 'new');
  });
}

test('同名移除再添加与行情更新同时发生，其他标的快照也必须重新读取', async (context) => {
  const { update, invalidated } = fixture(context);
  await update({
    scope_revision: 'scope-2',
    materials: [{ ...inventory.materials[0], revision: 2 }, inventory.materials[1]],
  });
  for (const key of [keys.targets, keys.snapshot(a), keys.snapshot(b)])
    assert.equal(invalidated(key), true);
  assert.equal(invalidated(keys.syncRunsFor(b)), false);
  assert.equal(invalidated(frozen), false);
});

test('连续失败时相同状态和原因不掩盖新记录，跨交易日也独立刷新采集记录', async (context) => {
  for (const day of ['2026-11-30', '2026-12-01']) {
    const { cache, invalidated } = fixture(context);
    const failed = {
      ...inventory,
      materials: [
        inventory.materials[0],
        { ...inventory.materials[1], state: 'needs_fetch', reasons: ['相同错误'] },
      ],
    };
    cache.setQueryData(keys.materials, failed);
    await reconcileMaterialUpdate(cache, a, cache.getQueryState(keys.materials), {
      inventory: {
        ...failed,
        expected_session: day,
        collection_revisions: { ...inventory.collection_revisions, [b]: 'second' },
      },
      collection: { errors: [] },
    });
    assert.equal(invalidated(keys.snapshot(b)), true);
    assert.equal(invalidated(keys.syncRunsFor(b)), true);
    assert.equal(invalidated(keys.targets), false);
  }
});
