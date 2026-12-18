import { useEffect, useRef } from 'react';
import type { EChartsOption } from 'echarts';
import { LineChart, CandlestickChart, BarChart } from 'echarts/charts';
import {
  AxisPointerComponent,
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
  AxisPointerComponent,
  GridComponent,
  TooltipComponent,
  LegendComponent,
  DataZoomComponent,
  MarkLineComponent,
  CanvasRenderer,
]);

export interface ChartZoomRequest {
  key: number;
  startValue: number;
  endValue: number;
}

export function Chart({
  option,
  label = 'ETF行情数据图表',
  height = 360,
  zoomRequest,
  onUserZoom,
}: {
  option: EChartsOption;
  label?: string;
  height?: number;
  zoomRequest?: ChartZoomRequest | null;
  onUserZoom?: () => void;
}) {
  const container = useRef<HTMLDivElement>(null);
  const chart = useRef<echarts.EChartsType | null>(null);
  const configured = useRef(false);
  const programmaticZoom = useRef(false);
  const onUserZoomRef = useRef(onUserZoom);

  useEffect(() => {
    onUserZoomRef.current = onUserZoom;
  }, [onUserZoom]);

  useEffect(() => {
    if (!container.current) return;
    const instance = echarts.init(container.current);
    chart.current = instance;
    const handleDataZoom = () => {
      if (!programmaticZoom.current) onUserZoomRef.current?.();
    };
    instance.on('datazoom', handleDataZoom);
    const observer = new ResizeObserver(() => instance.resize());
    observer.observe(container.current);
    return () => {
      observer.disconnect();
      instance.off('datazoom', handleDataZoom);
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

  useEffect(() => {
    if (!zoomRequest || !chart.current) return;
    programmaticZoom.current = true;
    try {
      chart.current.dispatchAction({
        type: 'dataZoom',
        startValue: zoomRequest.startValue,
        endValue: zoomRequest.endValue,
      });
    } finally {
      programmaticZoom.current = false;
    }
  }, [zoomRequest]);

  return (
    <div
      ref={container}
      style={{ height, width: '100%', minWidth: 0, overflow: 'hidden' }}
      role="img"
      aria-label={label}
    />
  );
}
