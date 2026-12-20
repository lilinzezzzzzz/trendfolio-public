import type { IntradayTrend } from '@/api/intraday';
import { SessionPath } from './intraday-session-path';
import { PeriodTables } from './intraday-period-tables';

export function TrendOverview({ trend }: { trend: IntradayTrend }) {
  const day = trend.periods.since_open;
  return (
    <>
      {day && <SessionPath trend={trend} day={day} />}
      <PeriodTables trend={trend} />
    </>
  );
}
