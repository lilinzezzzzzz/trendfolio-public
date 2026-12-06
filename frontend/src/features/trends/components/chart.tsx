import { useEffect, useRef } from 'react';
import type { EChartsOption } from 'echarts';
import { LineChart, CandlestickChart, BarChart } from 'echarts/charts';
import {
  GridComponent,
  TooltipComponent,
  LegendComponent,
  DataZoomComponent,
  MarkLineComponent,
} from 'echarts/components';
import * as echarts from 'echarts/core';
import { CanvasRenderer } from 'echarts/renderers';

echarts.use([
  LineChart,
  CandlestickChart,
  BarChart,
  GridComponent,
  TooltipComponent,
  LegendComponent,
  DataZoomComponent,
  MarkLineComponent,
  CanvasRenderer,
]);

export function Chart({ option, height = 360 }: { option: EChartsOption; height?: number }) {
  const container = useRef<HTMLDivElement>(null);
  const chart = useRef<echarts.EChartsType | null>(null);
  const configured = useRef(false);
  useEffect(() => {
    if (!container.current) return;
    const instance = echarts.init(container.current);
    chart.current = instance;
    const observer = new ResizeObserver(() => instance.resize());
    observer.observe(container.current);
    return () => {
      observer.disconnect();
      instance.dispose();
      chart.current = null;
      configured.current = false;
    };
  }, []);
  useEffect(() => {
    const updates = { ...option };
    // 默认缩放只在首次配置时应用；均线切换保留用户的观察窗口。
    if (configured.current) delete updates.dataZoom;
    chart.current?.setOption(updates, { replaceMerge: ['series'] });
    configured.current = true;
  }, [option]);
  return (
    <div
      ref={container}
      style={{ height, width: '100%', minWidth: 0, overflow: 'hidden' }}
      role="img"
      aria-label="ETF行情数据图表"
    />
  );
}
