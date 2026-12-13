import { Button, Tag } from '@douyinfe/semi-ui';
import { useMutation, useQuery } from '@tanstack/react-query';
import { useEffect, useState } from 'react';

import { collectIntraday, loadIntradayArchive, type IntradayReport } from '@/api/intraday';
import { Failure, Loading } from '@/components/query-state';

import { Metrics, Quotes } from './intraday-report';
import styles from './intraday.module.css';

function WindowData({
  symbol,
  day,
  cutoff,
  saved,
  onCollected,
}: {
  symbol: string;
  day: string;
  cutoff: string;
  saved?: IntradayReport;
  onCollected: () => void;
}) {
  const mutation = useMutation({
    mutationFn: (refresh: boolean) => collectIntraday(symbol, day, cutoff, refresh),
    retry: false,
    onSuccess: onCollected,
  });
  const report = mutation.data ?? saved;
  const [expired, setExpired] = useState('');
  const minute = report?.cutoff;
  useEffect(() => {
    if (cutoff || !minute || minute >= '14:57') return;
    const next = minute === '11:30' ? '13:00' : minute;
    const expires = Date.parse(`${day}T${next}:00+08:00`) + 60_000;
    const timer = window.setTimeout(() => setExpired(minute), Math.max(0, expires - Date.now()));
    return () => window.clearTimeout(timer);
  }, [cutoff, day, minute]);
  const stale = mutation.isError || mutation.isPending;
  return (
    <div className="content-stack">
      <div className="inline-controls">
        <Button theme="solid" disabled={mutation.isPending} onClick={() => mutation.mutate(false)}>
          {cutoff ? '获取同窗指标' : '获取最新分钟'}
        </Button>
        {report && (
          <Button disabled={mutation.isPending} onClick={() => mutation.mutate(true)}>
            重新采集
          </Button>
        )}
        {mutation.isPending && (
          <span role="status">正在核验分钟和分笔，首次采集可能需要一两分钟…</span>
        )}
      </div>
      {mutation.error && (
        <Failure
          error={mutation.error}
          onRetry={() => mutation.mutate(mutation.variables ?? false)}
          retryLabel="重试采集"
        />
      )}
      {report ? (
        <>
          {(stale || !mutation.data || expired === minute) && (
            <div>
              <Tag color="orange">
                {stale
                  ? '上次结果 · 尚未更新'
                  : expired === minute
                    ? '已过期 · 可获取最新分钟'
                    : '本地归档 · 非实时'}
              </Tag>
            </div>
          )}
          <Metrics report={report} />
        </>
      ) : (
        !stale && <p className="meta">该时点暂无本地指标。按需获取会访问行情源并保存证据。</p>
      )}
    </div>
  );
}

function DayData({ symbol, day, today }: { symbol: string; day: string; today: string }) {
  const [chosen, setChosen] = useState<string | null>(null);
  const archive = useQuery({
    queryKey: ['intraday', symbol, day],
    queryFn: ({ signal }) => loadIntradayArchive(symbol, day, signal),
    retry: false,
    refetchOnWindowFocus: false,
  });
  const reports = archive.data?.reports ?? [];
  const cutoff = chosen ?? (day === today ? '' : (reports[0]?.cutoff ?? '14:57'));
  const saved = cutoff ? reports.find((r) => r.cutoff === cutoff) : reports[0];
  return (
    <>
      <div className={styles.controls}>
        <label>
          截止分钟
          <input type="time" value={cutoff} onChange={(e) => setChosen(e.target.value)} />
        </label>
        {day === today && <Button onClick={() => setChosen('')}>最新完整分钟</Button>}
        {reports.length > 0 && (
          <label>
            本地回看
            <select
              value={saved && cutoff ? saved.cutoff : ''}
              onChange={(e) => setChosen(e.target.value)}
            >
              <option value="" disabled>
                选择已存时点
              </option>
              {reports.map((r) => (
                <option key={r.cutoff} value={r.cutoff}>
                  {r.cutoff} · {r.status === 'ready' ? '完整' : '部分'}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>
      {archive.isPending && <Loading />}
      {archive.error && (
        <Failure
          error={archive.error}
          onRetry={() => void archive.refetch()}
          retrying={archive.isFetching}
        />
      )}
      {archive.data?.gaps.map((g) => (
        <p role="status" key={g}>
          {g}
        </p>
      ))}
      {cutoff || day === today ? (
        <WindowData
          key={cutoff}
          symbol={symbol}
          day={day}
          cutoff={cutoff}
          saved={saved}
          onCollected={() => {
            void archive.refetch();
          }}
        />
      ) : (
        <p>回看历史交易日须填写截止分钟。</p>
      )}
      <h3>盘口与折溢价回放</h3>
      {archive.data && (
        <Quotes
          key={`quotes-${cutoff}`}
          quotes={archive.data.quotes}
          cutoff={cutoff || saved?.cutoff || ''}
        />
      )}
    </>
  );
}

export function Intraday({ symbol, latest }: { symbol: string; latest?: string }) {
  const today = new Date().toLocaleDateString('sv-SE', { timeZone: 'Asia/Shanghai' });
  const [day, setDay] = useState(latest ?? today);
  const [opened, setOpened] = useState(false);
  return (
    <details
      className={`disclosure ${styles.section}`}
      onToggle={(e) => setOpened(e.currentTarget.open)}
    >
      <summary>盘中量价与历史回看</summary>
      {opened && (
        <div className="content-stack">
          <div className={styles.heading}>
            <div className={styles.controls}>
              <label>
                交易日
                <input
                  type="date"
                  max={today}
                  value={day}
                  onChange={(e) => setDay(e.target.value)}
                />
              </label>
              <Button onClick={() => setDay(today)}>今天</Button>
            </div>
            <span className="meta">{symbol} · 北京时间 · 09:31–11:30 / 13:01–14:57</span>
          </div>
          {day && day <= today ? (
            <DayData key={day} symbol={symbol} day={day} today={today} />
          ) : (
            <p>请选择已到达的交易日。</p>
          )}
        </div>
      )}
    </details>
  );
}
