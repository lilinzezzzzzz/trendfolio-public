import { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';

import { prepareMaterials, invalidateResearchData, researchKeys } from '@/api/research';

export function useMaterialUpdate() {
  const cache = useQueryClient();
  const [feedback, setFeedback] = useState<
    Record<string, { type: 'success' | 'warning' | 'error'; text: string }>
  >({});
  const mutation = useMutation({
    mutationFn: prepareMaterials,
    onMutate: (symbol) =>
      setFeedback((current) => {
        const next = { ...current };
        delete next[symbol];
        return next;
      }),
    onSuccess: (result, symbol) => {
      cache.setQueryData(researchKeys.materials, result.inventory);
      const ready = result.inventory.materials.find((row) => row.symbol === symbol)?.analysis_ready;
      const reused = result.collection.diagnostics.find((row) => row.symbol === symbol)?.reused;
      setFeedback((current) => ({
        ...current,
        [symbol]: {
          type: result.collection.errors.length || !ready ? 'warning' : 'success',
          text: result.collection.errors.length
            ? `更新未完成，已有行情保留：${result.collection.errors.join('；')}`
            : `${reused ? '已复用本地有效行情' : '行情已更新并保存在本地'}${ready ? '' : '；仍有待核实事项，见标的详情'}`,
        },
      }));
    },
    onError: (error: Error, symbol) =>
      setFeedback((current) => ({
        ...current,
        [symbol]: { type: 'error', text: `更新失败，已有行情保留：${error.message}` },
      })),
    onSettled: async () => {
      await invalidateResearchData(cache);
    },
  });
  return { mutation, feedback };
}
