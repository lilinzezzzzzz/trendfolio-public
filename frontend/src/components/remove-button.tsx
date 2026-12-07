import { IconDelete } from '@douyinfe/semi-icons';
import type { MouseEventHandler } from 'react';

import { IconActionButton, type IconActionAppearance } from '@/components/icon-action-button';

type RemoveButtonProps = IconActionAppearance & {
  label: string;
  disabled?: boolean;
  onClick: MouseEventHandler<HTMLButtonElement>;
};

export function RemoveButton({ type = 'danger', ...props }: RemoveButtonProps) {
  return <IconActionButton {...props} type={type} icon={<IconDelete aria-hidden />} />;
}
