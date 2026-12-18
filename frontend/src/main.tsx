import '@douyinfe/semi-ui/react19-adapter';
import React from 'react';
import { ConfigProvider } from '@douyinfe/semi-ui';
import zhCN from '@douyinfe/semi-ui/lib/es/locale/source/zh_CN';
import { QueryClientProvider } from '@tanstack/react-query';
import { RouterProvider } from 'react-router-dom';
import ReactDOM from 'react-dom/client';

import { applicationInfo } from '@/config';
import { StatusToastRegion } from '@/components/status-toast';
import { queryClient } from '@/lib/query-client';
import { router } from '@/router';

import '@/styles/global.css';
import '@/styles/web.css';

document.title = `${applicationInfo.title} · ETF波段与趋势预测`;

const container = document.getElementById('root');
if (!container) throw new Error('Missing application root');
ReactDOM.createRoot(container).render(
  <React.StrictMode>
    <ConfigProvider locale={zhCN}>
      <QueryClientProvider client={queryClient}>
        <RouterProvider router={router} />
      </QueryClientProvider>
      <StatusToastRegion />
    </ConfigProvider>
  </React.StrictMode>,
);
