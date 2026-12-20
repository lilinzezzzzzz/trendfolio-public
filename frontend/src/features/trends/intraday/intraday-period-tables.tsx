import type { IntradayTrend } from '@/api/intraday';
import { DataTable } from '@/components/data-table';

import { fmt, pct, price, range, ratio, yi, periodChange } from './intraday-format';

type Period = IntradayTrend['periods'][string];
type PriceRow = Period & { label: string };

function periodRows(trend: IntradayTrend, labels: Record<string, string>): PriceRow[] {
  return Object.entries(labels).flatMap(([key, label]) => {
    const period = trend.periods[key];
    return period ? [{ ...period, label }] : [];
  });
}

function PeriodName({ row }: { row: PriceRow }) {
  return (
    <>
      {row.label}
      <div className="meta">{range(row)}</div>
    </>
  );
}

function PriceTable({ rows }: { rows: PriceRow[] }) {
  return (
    <DataTable
      label="分时量价与均价"
      rowKey="label"
      rows={rows}
      showFooter={false}
      minWidth={890}
      columns={[
        { title: '窗口', rowHeader: true, sticky: true, cell: (r) => <PeriodName row={r} /> },
        {
          title: '起价 / 收价',
          cell: (r) => (
            <>
              {price(r.p0)} / {price(r.close)}
              <div className="meta">
                {r.prior_minute ? r.prior_minute + ' 收' : r.start + ' 开'}
              </div>
            </>
          ),
        },
        { title: '涨跌幅', cell: (r) => r.price_gap ?? periodChange(r) },
        { title: '高 / 低', cell: (r) => price(r.high) + ' / ' + price(r.low) },
        {
          title: '量 / 额（亿）',
          cell: (r) => r.volume_gap ?? yi(r.volume_shares) + ' / ' + yi(r.amount_cny),
        },
        {
          title: 'VWAP · 偏离',
          cell: (r) => (
            <>
              {fmt(r.vwap, 5)}
              <div className="meta">{pct(r.deviation_pct)}</div>
            </>
          ),
        },
        {
          title: '环比前窗',
          cell: (r) => r.local_gap ?? [ratio(r.local_ratio), r.local_label].join(' '),
        },
        {
          title: '昨日同窗',
          cell: (r) => r.yesterday_gap ?? [ratio(r.yesterday_ratio), r.yesterday_label].join(' '),
        },
      ]}
    />
  );
}

function PushTable({ rows }: { rows: PriceRow[] }) {
  return (
    <DataTable
      label="买卖盘推动能力"
      rowKey="label"
      rows={rows}
      showFooter={false}
      minWidth={880}
      columns={[
        { title: '窗口', rowHeader: true, sticky: true, cell: (r) => <PeriodName row={r} /> },
        { title: '涨跌（基点）', cell: (r) => fmt(r.change_bp) },
        {
          title: '主动买 / 卖（亿元）',
          cell: (r) => r.flow_gap ?? yi(r.buy_cny) + ' / ' + yi(r.sell_cny),
        },
        { title: '中性 / 净额', cell: (r) => yi(r.neutral_cny) + ' / ' + yi(r.net_amount_cny) },
        { title: '买占比', cell: (r) => pct(r.buy_ratio_pct) },
        { title: '总额口径', cell: (r) => fmt(r.bp_per_100m_cny) },
        { title: '买盘推动', cell: (r) => r.buy_gap ?? fmt(r.buy_bp_per_100m_cny) },
        { title: '卖盘推动', cell: (r) => r.sell_gap ?? fmt(r.sell_bp_per_100m_cny) },
      ]}
    />
  );
}

export function PeriodTables({ trend }: { trend: IntradayTrend }) {
  const rows = periodRows(trend, {
    since_open: '开盘累计',
    morning: '上午',
    afternoon: '午后',
    '60m': '60m',
    '30m': '30m',
    '15m': '15m',
    '5m': '5m',
  });
  const quarters = periodRows(trend, {
    quarter_1: '第 1 段',
    quarter_2: '第 2 段',
    quarter_3: '第 3 段',
    quarter_4: '第 4 段',
  });
  return (
    <>
      <h4>分时量价 · 价格为元，量为亿份，额为亿元</h4>
      <PriceTable rows={rows} />
      <h4>买卖盘推动能力 · 基点/亿元</h4>
      <PushTable rows={rows} />
      <p className="meta">
        通达信聚合分笔按方向估算。总额与买盘用同窗涨跌基点分别除以成交总额、主动买额，卖盘用反向涨跌基点除以主动卖额。三项共享价格变化，仅描述同期表现。
      </p>
      <h4>最近 60 分钟 · 四段相邻 15 分钟</h4>
      {quarters.length === 4 ? (
        <DataTable
          label="最近60分钟四段明细"
          rows={quarters}
          rowKey="label"
          showFooter={false}
          minWidth={880}
          columns={[
            { title: '时段', rowHeader: true, sticky: true, cell: range },
            {
              title: '高 / 低（元）',
              cell: (r) => r.price_gap ?? price(r.high) + ' / ' + price(r.low),
            },
            { title: '收价', cell: (r) => price(r.close) },
            { title: '涨跌幅', cell: periodChange },
            {
              title: '主动买 / 卖（亿元）',
              cell: (r) => r.flow_gap ?? yi(r.buy_cny) + ' / ' + yi(r.sell_cny),
            },
            { title: '净额（亿元）', cell: (r) => yi(r.net_amount_cny) },
            { title: '买占比', cell: (r) => pct(r.buy_ratio_pct) },
            {
              title: '买 / 卖推动',
              cell: (r) =>
                [
                  r.buy_gap ?? fmt(r.buy_bp_per_100m_cny),
                  r.sell_gap ?? fmt(r.sell_bp_per_100m_cny),
                ].join(' / '),
            },
          ]}
        />
      ) : (
        <p className="meta">
          当前半场仅 {trend.half_minutes} 分钟。满 60 分钟后可查看四段明细，午休前后分开计算。
        </p>
      )}
    </>
  );
}
