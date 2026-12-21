import { queryOptions, type QueryClient } from '@tanstack/react-query';
import { refreshQueries } from '@/lib/query-refresh';
import { requestJSON } from '@/api/client';
import type { components } from '@/types/api.generated';

export type IntradayReport = components['schemas']['IntradayReport'];
export type IntradayTrend = components['schemas']['IntradayTrend'];
export type IntradayArchive = components['schemas']['IntradayArchive'];

const path = (symbol: string) => `/api/v1/market/${encodeURIComponent(symbol)}/intraday` as const;

export async function loadIntradayArchive(symbol: string, day: string, signal: AbortSignal) {
  const data = await requestJSON<IntradayArchive>(
    `${path(symbol)}?trade_date=${encodeURIComponent(day)}`,
    {
      signal,
    },
  );
  if (
    data.symbol !== symbol ||
    data.trade_date !== day ||
    data.reports.some((r) => r.symbol !== symbol || r.trade_date !== day) ||
    data.quotes.some((q) => q.symbol !== symbol || q.quote_time.slice(0, 10) !== day)
  ) {
    throw new Error('本地归档与所选标的或交易日不符');
  }
  return data;
}

export async function collectIntraday(
  symbol: string,
  day: string,
  cutoff: string,
  refresh: boolean,
) {
  const input: components['schemas']['IntradayRequest'] = {
    trade_date: day,
    cutoff: cutoff || null,
    refresh,
  };
  const report = await requestJSON<IntradayReport>(`${path(symbol)}/collect`, {
    method: 'POST',
    body: input,
    timeoutSeconds: 165,
  });
  if (
    report.symbol !== symbol ||
    report.trade_date !== day ||
    (cutoff && report.cutoff !== cutoff)
  ) {
    throw new Error('采集结果与所选标的、交易日或截止分钟不符');
  }
  return report;
}

export function intradayArchiveQuery(symbol: string, day: string) {
  return queryOptions({
    queryKey: ['intraday', symbol, day] as const,
    queryFn: ({ signal }) => loadIntradayArchive(symbol, day, signal),
    retry: false,
    refetchOnWindowFocus: false,
  });
}

export function refreshIntradayArchive(cache: QueryClient, symbol: string, day: string) {
  return refreshQueries(cache, intradayArchiveQuery(symbol, day).queryKey);
}
