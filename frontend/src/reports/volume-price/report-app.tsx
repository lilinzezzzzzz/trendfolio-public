import { useMemo } from 'react';
import { Banner } from '@douyinfe/semi-ui';
import { Section } from '@/components/content-section';
import { Chart } from '@/components/charts/chart';
import { buildReportChartOption } from './chart-option';
import { RecentIndicators, SessionIndicators } from './indicator-table';
import { LeverageTable } from './leverage-table';
import { ReportFooter } from './report-footer';
import { ReportHeader, MetricCards } from './report-summary';
import type { VolumePriceReportData } from '../../../contracts/volume-price/schema';
import styles from './volume-price-report.module.css';

export function VolumePriceReportApp({ data }: { data: VolumePriceReportData }) {
  const chartOption = useMemo(
    () => (data.chart ? buildReportChartOption(data.chart) : null),
    [data.chart],
  );

  return (
    <div className={styles.shell}>
      <ReportHeader data={data} />
      <main className={`${styles.wrap} ${styles.main}`}>
        <MetricCards metrics={data.metrics} />
        <RecentIndicators recent={data.recentWindows} />
        <SessionIndicators breakdown={data.sessionBreakdown} />
        {chartOption && (
          <Section surface="card" title="同窗走势图">
            {data.chart?.description && (
              <p className={styles.sectionNote}>{data.chart.description}</p>
            )}
            <Chart option={chartOption} height={360} />
            {data.chart?.caption && <p className={styles.sectionNote}>{data.chart.caption}</p>}
          </Section>
        )}

        <LeverageTable session={data.session} leverage={data.leverage} />
        {data.gaps && data.gaps.length > 0 && (
          <Banner
            type="warning"
            bordered
            closeIcon={null}
            title="数据缺口与口径提示"
            description={
              <ul className={styles.gapList}>
                {data.gaps.map((gap, idx) => (
                  <li key={idx}>{gap}</li>
                ))}
              </ul>
            }
          />
        )}
      </main>

      <ReportFooter data={data} />
    </div>
  );
}
