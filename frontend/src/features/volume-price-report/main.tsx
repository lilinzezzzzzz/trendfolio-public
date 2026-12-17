import '@douyinfe/semi-ui/react19-adapter';
import React from 'react';
import { Banner, ConfigProvider } from '@douyinfe/semi-ui';
import zhCN from '@douyinfe/semi-ui/lib/es/locale/source/zh_CN';
import ReactDOM from 'react-dom/client';

import '@/styles/global.css';

import { readArchivedReport } from '../../../scripts/reports/volume-price/validate';
import { VolumePriceReportApp } from './volume-price-report-app';

function readReportData() {
  const el = document.getElementById('report-data');
  try {
    const data: unknown = JSON.parse(el?.textContent ?? '');
    return readArchivedReport(data);
  } catch (error) {
    return {
      problem:
        error instanceof Error && !(error instanceof SyntaxError)
          ? error.message
          : '请核对嵌入的 JSON 数据格式。',
    };
  }
}

const container = document.getElementById('root');
if (container) {
  const result = readReportData();
  if ('data' in result) {
    document.title = `${result.data.symbol} ${result.data.name} · 量价纯指标报告`;
  }
  ReactDOM.createRoot(container).render(
    <React.StrictMode>
      <ConfigProvider locale={zhCN}>
        {'data' in result ? (
          <>
            {result.ignoredSources > 0 && (
              <Banner
                type="warning"
                closeIcon={null}
                title={`已隐藏 ${result.ignoredSources} 条格式无效或非 HTTPS 的来源。`}
              />
            )}
            <VolumePriceReportApp data={result.data} />
          </>
        ) : (
          <div style={{ maxWidth: 720, margin: '32px auto', padding: '0 16px' }}>
            <Banner
              type="danger"
              bordered
              closeIcon={null}
              title="报告数据无法读取"
              description={result.problem}
            />
          </div>
        )}
      </ConfigProvider>
    </React.StrictMode>,
  );
}
