import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  createStrategy,
  updateStrategy,
  setStrategyArchived,
  resetStrategy,
  getStrategy,
  strategyKeys,
  strategyQueries,
} from '@/api/strategies';
import type { StrategyDetail } from '@/api/types';

type Draft = Pick<StrategyDetail, 'name' | 'description' | 'markdown'>;

function draftFrom(initial?: StrategyDetail, copy?: StrategyDetail): Draft {
  const source = initial ?? copy;
  return {
    name: initial?.name ?? (copy ? copy.name + ' 副本' : ''),
    description: source?.description ?? '',
    markdown: source?.markdown ?? '',
  };
}

export function useStrategyEditor(
  initial: StrategyDetail | undefined,
  copy: StrategyDetail | undefined,
  onCreated: (id: string) => void,
) {
  const cache = useQueryClient();
  const [saved, setSaved] = useState(initial);
  const [fields, setFields] = useState(() => draftFrom(initial, copy));
  const [requestId] = useState(() => crypto.randomUUID());
  const [history, setHistory] = useState<number | null>(null);
  const historical = useQuery(strategyQueries.revision(saved?.id, history));
  const readonly = saved?.archived || history !== null;
  const mutation = useMutation({
    mutationFn: async (action: 'save' | 'archive' | 'reload' | 'reset') => {
      if (action === 'save') {
        const document = { ...fields, symbols: saved?.symbols ?? [] };
        return saved ? updateStrategy(saved, document) : createStrategy(document, requestId);
      }
      if (!saved) throw new Error('请先保存策略');
      if (action === 'reload') return getStrategy(saved.id);
      if (action === 'archive') return setStrategyArchived(saved, !saved.archived);
      if (!saved.built_in) throw new Error('只有内置策略可恢复默认');
      return resetStrategy(saved);
    },
    onSuccess: async (row) => {
      setSaved(row);
      setFields(draftFrom(row));
      cache.setQueryData(strategyKeys.detail(row.id), row);
      await cache.invalidateQueries({ queryKey: strategyKeys.list });
      if (!initial) onCreated(row.id);
    },
  });
  const view = history === null ? saved : historical.data;
  const dirty =
    !saved ||
    fields.name !== saved.name ||
    fields.description !== saved.description ||
    fields.markdown !== saved.markdown;
  const content = history === null ? fields.markdown : view?.markdown;

  return {
    saved,
    fields,
    edit: (patch: Partial<Draft>) => setFields((current) => ({ ...current, ...patch })),
    history,
    setHistory,
    historical,
    readonly,
    mutation,
    view,
    dirty,
    content,
  };
}
