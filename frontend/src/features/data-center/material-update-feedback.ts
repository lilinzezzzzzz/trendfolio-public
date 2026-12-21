import type { MaterialUpdateResult } from '@/api/types';

const sourceLabels = new Map([
  ['nav', '净值'],
  ['daily', '日线'],
  ['cache', '缓存'],
  ['timeout', '超时'],
]);

export function materialUpdateFeedback(
  { inventory, collection }: MaterialUpdateResult,
  symbol: string,
) {
  const ready = inventory.materials.find((row) => row.symbol === symbol)?.analysis_ready;
  const diagnostic = collection.diagnostics.find((row) => row.symbol === symbol);
  const messages = [];
  if (collection.errors.length) {
    messages.push(`更新未完成，已有行情保留：${collection.errors.join('；')}`);
  } else {
    const success = diagnostic?.reused ? '已复用本地有效行情' : '行情已更新并保存在本地';
    messages.push(success);
    if (!ready) messages.push('仍有待核实事项，见标的详情');
  }
  const failures = Object.entries(diagnostic?.hithink_errors ?? {});
  if (failures.length) {
    const details = failures.map(
      ([kind, reason]) => `${sourceLabels.get(kind) ?? kind}（${reason}）`,
    );
    messages.push(`同花顺补取未完成：${details.join('、')}`);
  }
  const type = ready && !collection.errors.length && !failures.length ? 'success' : 'warning';
  return { type, text: messages.join('；') } as const;
}
