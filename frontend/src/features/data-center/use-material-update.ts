import { useLayoutEffect, useRef, useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';

import { prepareMaterials, researchQueries } from '@/api/research';
import { reconcileMaterialUpdate } from '@/api/research-cache';
import { statusToast } from '@/lib/status-toast';

import { materialUpdateFeedback } from './material-update-feedback';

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
      const { type, text } = materialUpdateFeedback(result, symbol);
      if (type === 'success') {
        const view = activeView.current;
        if (view && (view.detailSymbol === undefined || view.detailSymbol === symbol)) {
          statusToast.success(`${symbol}：${text}`);
        }
        return;
      }
      setFeedback((current) => ({ ...current, [symbol]: { type, text } }));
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
