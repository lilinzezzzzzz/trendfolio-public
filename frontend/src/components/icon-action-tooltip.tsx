import { Tooltip } from '@douyinfe/semi-ui';
import { cloneElement, useEffect, useState, type AriaAttributes, type ReactElement } from 'react';

export function IconActionTooltip({
  label,
  children,
}: {
  label: string;
  children: ReactElement<AriaAttributes>;
}) {
  const [visible, setVisible] = useState(false);

  useEffect(() => {
    if (!visible) return;

    function dismissOnEscape(event: KeyboardEvent) {
      if (event.key === 'Escape' && !event.defaultPrevented) setVisible(false);
    }

    // Tooltip 自带的 Esc 处理只在提示或触发控件获得焦点时生效。
    document.addEventListener('keydown', dismissOnEscape);
    return () => document.removeEventListener('keydown', dismissOnEscape);
  }, [visible]);

  return (
    <Tooltip
      content={label}
      position="bottom"
      visible={visible}
      onVisibleChange={setVisible}
      closeOnEsc
    >
      {cloneElement(children, {
        'aria-label': label,
        // 提示和控件名称相同，覆盖 Semi 自动添加的描述以免重复朗读。
        'aria-describedby': undefined,
      })}
    </Tooltip>
  );
}
