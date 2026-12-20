import type { QueryClient, QueryState } from '@tanstack/react-query';

import { refreshQueries } from '@/lib/query-refresh';
import { researchKeys, researchQueries } from './research';
import type { MaterialInventory, MaterialUpdateResult } from './types';

export async function refreshResearchScope(cache: QueryClient, symbol: string) {
  // 预测校验的快照版本包含整个观察范围的修订，采集记录则只按标的读取。
  await Promise.all([
    refreshQueries(cache, researchKeys.targets),
    refreshQueries(cache, researchKeys.materials),
    refreshQueries(cache, researchKeys.snapshots),
    refreshQueries(cache, researchKeys.syncRunsFor(symbol)),
  ]);
}

export async function reconcileMaterialUpdate(
  cache: QueryClient,
  symbol: string,
  before: QueryState<MaterialInventory> | undefined,
  result: MaterialUpdateResult | undefined,
) {
  const targets = cache.getQueryData(researchQueries.targets.queryKey);
  // 请求失败、并发写入或库存仍在读取时，不能用迟到的整份库存覆盖当前状态。
  if (
    !result ||
    !targets ||
    !before?.data ||
    before.status !== 'success' ||
    before.isInvalidated ||
    before.fetchStatus !== 'idle' ||
    cache.getQueryState(researchKeys.materials) !== before
  ) {
    return refreshResearchScope(cache, symbol);
  }

  const previous = before.data;
  const { inventory, collection } = result;
  const rows = new Map(inventory.materials.map((row) => [row.symbol, row]));
  if (
    !rows.has(symbol) ||
    rows.size !== inventory.materials.length ||
    rows.size !== targets.length ||
    rows.size !== previous.materials.length ||
    targets.some((target) => rows.get(target.symbol)?.name !== target.name)
  ) {
    return refreshResearchScope(cache, symbol);
  }

  // 单标的补取可能同时补齐交易日历，跨日或应完成交易日变化也会影响其他快照。
  const calendarChanged =
    previous.checked_at.slice(0, 10) !== inventory.checked_at.slice(0, 10) ||
    previous.expected_session !== inventory.expected_session ||
    previous.calendar_source !== inventory.calendar_source ||
    previous.calendar_warning !== inventory.calendar_warning;
  const scopeChanged =
    !previous.scope_revision || previous.scope_revision !== inventory.scope_revision;
  const refreshSnapshots = scopeChanged || calendarChanged;
  const changed = new Set([symbol]);
  for (const row of previous.materials) {
    const next = rows.get(row.symbol);
    if (!next || next.name !== row.name) return refreshResearchScope(cache, symbol);
    // 同样的失败原因也可能来自新的采集尝试。旧响应缺少版本时保守刷新。
    const attempt = previous.collection_revisions?.[row.symbol];
    if (
      !attempt ||
      attempt !== inventory.collection_revisions?.[row.symbol] ||
      next.revision !== row.revision
    )
      changed.add(row.symbol);
  }

  cache.setQueryData(researchQueries.materials.queryKey, inventory);
  const reads = [];
  if (collection.errors.length) reads.push(refreshQueries(cache, researchKeys.materials));
  if (scopeChanged) reads.push(refreshQueries(cache, researchKeys.targets));
  if (refreshSnapshots) reads.push(refreshQueries(cache, researchKeys.snapshots));
  for (const code of changed) {
    if (!refreshSnapshots) reads.push(refreshQueries(cache, researchKeys.snapshot(code)));
    reads.push(refreshQueries(cache, researchKeys.syncRunsFor(code)));
  }
  await Promise.all(reads);
}
