import type { IntradayReport } from '@/api/intraday';
import { DataTable } from '@/components/data-table';

import { fmt, pct, price, range, ratio, yi } from './intraday-format';
import styles from './intraday.module.css';

export function TradingActivity({ report }: { report: IntradayReport }) {
  const latest = report.phases.at(-1);
  return (
    <>
      <h4>价格变化 · 相邻等长窗口</h4>
      <DataTable
        label="价格变化"
        rows={report.motion}
        rowKey="minutes"
        showFooter={false}
        minWidth={660}
        columns={[
          { title: '窗口', cell: (r) => r.minutes + 'm · ' + range(r), rowHeader: true },
          { title: '速度（基点/分钟）', cell: (r) => r.reason ?? fmt(r.speed) },
          { title: '加速度（基点/分钟²）', cell: (r) => r.acceleration_gap ?? fmt(r.acceleration) },
          { title: '基点/亿元', cell: (r) => fmt(r.bp_per_100m_cny) },
        ]}
      />
      <h4>连续量能 · 半场开盘起每 5 分钟</h4>
      <p>
        {latest
          ? `${range(latest)} · ${latest.reason ?? latest.level ?? '前三窗基准不足'}${latest.high_pullback ? ' · 高量缩量' : ''} · 基准 ${yi(latest.baseline_shares)} 亿份 · 相对基准 ${ratio(latest.baseline_ratio)}`
          : '本半场尚无完整 5 分钟窗'}
      </p>
      {latest && (
        <details className={styles.details}>
          <summary>查看连续窗口与固定基准</summary>
          <DataTable
            label="连续五分钟量能"
            rows={[...report.phases].reverse()}
            rowKey="end"
            minWidth={850}
            columns={[
              { title: '窗口', cell: range, rowHeader: true },
              { title: '亿份', cell: (r) => yi(r.volume_shares) },
              {
                title: '环比',
                cell: (r) => [ratio(r.local_ratio), r.local_label, r.sequence].join(' '),
              },
              {
                title: '较昨日',
                cell: (r) =>
                  r.yesterday_gap ?? [ratio(r.yesterday_ratio), r.yesterday_label].join(' '),
              },
              { title: '基准（亿份）', cell: (r) => yi(r.baseline_shares) },
              { title: '相对基准', cell: (r) => ratio(r.baseline_ratio) },
              {
                title: '水平',
                cell: (r) =>
                  r.reason ??
                  [
                    r.level ?? '基准不足',
                    r.streak ? r.streak + ' 窗' : '',
                    r.high_pullback ? '高量缩量' : '',
                  ].join(' '),
              },
            ]}
          />
        </details>
      )}
      <h4>相邻三段主动成交 · 亿元</h4>
      <DataTable
        label="相邻主动成交"
        rows={report.flows}
        rowKey="end"
        minWidth={565}
        empty="本半场暂无完整分段"
        showFooter={false}
        columns={[
          { title: '5 分钟窗', cell: range, rowHeader: true },
          { title: '主动买', cell: (r) => yi(r.buy_cny) },
          { title: '主动卖', cell: (r) => yi(r.sell_cny) },
          { title: '买占比', cell: (r) => r.reason ?? pct(r.buy_ratio_pct) },
          { title: '净额', cell: (r) => yi(r.net_amount_cny) },
        ]}
      />
      <p className="meta">
        按通达信聚合分笔方向估算，买占比仅计已分类买卖额。三段从截止分钟倒推，不跨午休。
      </p>
      <h4>历史分价 · 连续竞价成交密集区</h4>
      <div className={styles.grid}>
        {report.profiles.map((p) => (
          <div key={p.days} className={styles.tile}>
            <strong>
              前 {p.days} 日 · {p.valid_count}/{p.days} 日有效
            </strong>
            <span>峰值价 POC {fmt(p.poc_price, 3, ' 元')}</span>
            <span>
              70% 密集区
              {p.value_area_low != null
                ? price(p.value_area_low) + '–' + price(p.value_area_high) + ' 元'
                : '待核实'}
            </span>
            <span className="meta">
              {p.sessions[0]} 至 {p.sessions.at(-1)} · 覆盖 {pct(p.value_area_coverage_pct)}
            </span>
            {p.sessions.length < p.days && <span>交易日历不足 {p.days} 日</span>}
            {Object.keys(p.gaps).length > 0 && (
              <details>
                <summary>分笔缺口</summary>
                {Object.entries(p.gaps).map(([d, g]) => (
                  <div key={d}>
                    {d} · {g}
                  </div>
                ))}
              </details>
            )}
          </div>
        ))}
      </div>
    </>
  );
}
