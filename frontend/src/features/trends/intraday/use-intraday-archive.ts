import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import { collectIntraday, intradayArchiveQuery, refreshIntradayArchive } from '@/api/intraday';
import { expiresAt } from './intraday-session';

export function useIntradayArchive(symbol: string, day: string) {
  return useQuery(intradayArchiveQuery(symbol, day));
}

export function useCollection(symbol: string, day: string, cutoff: string) {
  const cache = useQueryClient();
  return useMutation({
    mutationFn: (refresh: boolean) => collectIntraday(symbol, day, cutoff, refresh),
    retry: false,
    onSuccess: (report) => refreshIntradayArchive(cache, report.symbol, report.trade_date),
  });
}

export function useExpired(day: string, minute?: string) {
  const [expired, setExpired] = useState<number>();
  const deadline = minute ? expiresAt(day, minute) : null;
  useEffect(() => {
    if (deadline === null) return;
    const timer = window.setTimeout(() => setExpired(deadline), Math.max(0, deadline - Date.now()));
    return () => window.clearTimeout(timer);
  }, [deadline]);
  return expired === deadline;
}
