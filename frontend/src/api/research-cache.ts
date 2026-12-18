import type { QueryClient, QueryKey, QueryState } from '@tanstack/react-query';

import { researchKeys, researchQueries } from './research';
import type { MaterialInventory, MaterialUpdateResult } from './types';

async function refresh(cache: QueryClient, queryKey: QueryKey) {
  // 失效时若首次读取尚未完成，先取消旧请求，避免复用写入前的结果。
  const filter = { queryKey };
  await cache.cancelQueries(filter);
  await cache.invalidateQueries(filter);
}

export async function refreshResearchScope(cache: QueryClient, symbol: string) {
  // 预测校验的快照版本包含整个观察范围的修订，采集记录则只按标的读取。
  await Promise.all([
    refresh(cache, researchKeys.targets),
    refresh(cache, researchKeys.materials),
    refresh(cache, researchKeys.snapshots),
    refresh(cache, researchKeys.syncRunsFor(symbol)),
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
  const changed = new Set([symbol]);
  for (const row of previous.materials) {
    const next = rows.get(row.symbol);
    if (!next || next.name !== row.name) return refreshResearchScope(cache, symbol);
    // 其他标的采集失败也可能改变资料状态，但不会写入新行情修订。
    const assessmentChanged =
      row.state !== next.state ||
      row.reasons.length !== next.reasons.length ||
      row.reasons.some((reason, index) => reason !== next.reasons[index]);
    if (next.revision !== row.revision || (!calendarChanged && assessmentChanged))
      changed.add(row.symbol);
  }

  cache.setQueryData(researchQueries.materials.queryKey, inventory);
  const reads = [];
  if (collection.errors.length) reads.push(refresh(cache, researchKeys.materials));
  if (calendarChanged) reads.push(refresh(cache, researchKeys.snapshots));
  for (const code of changed) {
    if (!calendarChanged) reads.push(refresh(cache, researchKeys.snapshot(code)));
    reads.push(refresh(cache, researchKeys.syncRunsFor(code)));
  }
  await Promise.all(reads);
}
