import { useLayoutEffect, useRef, useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';

import { prepareMaterials, researchQueries } from '@/api/research';
import { reconcileMaterialUpdate } from '@/api/research-cache';
import { statusToast } from '@/lib/status-toast';

export function useMaterialUpdate(detailSymbol?: string) {
  const cache = useQueryClient();
  const activeView = useRef<{ detailSymbol?: string } | null>(null);
  useLayoutEffect(() => {
    activeView.current = { detailSymbol };
    return () => {
      activeView.current = null;
    };
  }, [detailSymbol]);
  const [feedback, setFeedback] = useState<
    Record<string, { type: 'warning' | 'error'; text: string }>
  >({});
  const mutation = useMutation({
    mutationFn: prepareMaterials,
    onMutate: (symbol) => {
      setFeedback((current) => {
        const next = { ...current };
        delete next[symbol];
        return next;
      });
      return cache.getQueryState(researchQueries.materials.queryKey);
    },
    onSuccess: (result, symbol) => {
      const ready = result.inventory.materials.find((row) => row.symbol === symbol)?.analysis_ready;
      const reused = result.collection.diagnostics.find((row) => row.symbol === symbol)?.reused;
      const successText = reused ? '已复用本地有效行情' : '行情已更新并保存在本地';
      if (ready && !result.collection.errors.length) {
        const view = activeView.current;
        if (view && (view.detailSymbol === undefined || view.detailSymbol === symbol)) {
          statusToast.success(`${symbol}：${successText}`);
        }
        return;
      }
      const text = result.collection.errors.length
        ? `更新未完成，已有行情保留：${result.collection.errors.join('；')}`
        : `${successText}；仍有待核实事项，见标的详情`;
      setFeedback((current) => ({
        ...current,
        [symbol]: { type: 'warning', text },
      }));
    },
    onError: (error: Error, symbol) =>
      setFeedback((current) => ({
        ...current,
        [symbol]: { type: 'error', text: `更新失败，已有行情保留：${error.message}` },
      })),
    onSettled: (result, _error, symbol, before) =>
      reconcileMaterialUpdate(cache, symbol, before, result),
  });
  return { mutation, feedback };
}
