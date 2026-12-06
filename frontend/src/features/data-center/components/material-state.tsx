import { Tag } from '@douyinfe/semi-ui';
import type { MaterialStatus } from '@/api/types';

export function MaterialState({ material }: { material?: MaterialStatus }) {
  const labels = {
    needs_calendar: '日历待核实',
    needs_fetch: '行情待更新',
    limited: '资料待核实',
    reusable: '资料待核实',
  };
  return (
    <Tag color={material?.analysis_ready ? 'green' : 'orange'}>
      {!material ? '状态待核实' : material.analysis_ready ? '可用于分析' : labels[material.state]}
    </Tag>
  );
}
