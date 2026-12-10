import '@douyinfe/semi-ui/react19-adapter';
import React from 'react';
import { Banner, ConfigProvider } from '@douyinfe/semi-ui';
import zhCN from '@douyinfe/semi-ui/lib/es/locale/source/zh_CN';
import ReactDOM from 'react-dom/client';

import '@/styles/global.css';

import { VolumePriceReportApp } from './volume-price-report-app';
import type { VolumePriceReportData } from './types';

function readReportData(): VolumePriceReportData | null {
  const el = document.getElementById('report-data');
  if (!el?.textContent) return null;
  try {
    return JSON.parse(el.textContent) as VolumePriceReportData;
  } catch {
    return null;
  }
}

const container = document.getElementById('root');
if (container) {
  const data = readReportData();
  if (data?.symbol && data?.name) {
    document.title = `${data.symbol} ${data.name} · 量价纯指标报告`;
  }
  ReactDOM.createRoot(container).render(
    <React.StrictMode>
      <ConfigProvider locale={zhCN}>
        {data ? (
          <VolumePriceReportApp data={data} />
        ) : (
          <div style={{ maxWidth: 720, margin: '32px auto', padding: '0 16px' }}>
            <Banner
              type="danger"
              bordered
              closeIcon={null}
              title="报告数据无法读取"
              description="请核对嵌入的 JSON 数据格式。"
            />
          </div>
        )}
      </ConfigProvider>
    </React.StrictMode>,
  );
}
