import { IconRefresh } from '@douyinfe/semi-icons';

import { IconActionButton, type IconActionAppearance } from '@/components/icon-action-button';

type RefreshButtonProps = IconActionAppearance & {
  label: string;
  busy?: boolean;
  disabled?: boolean;
  onClick: () => void;
};

export function RefreshButton({ busy, ...props }: RefreshButtonProps) {
  return (
    <IconActionButton
      {...props}
      busy={busy}
      icon={<IconRefresh aria-hidden className={busy ? 'is-spinning' : undefined} />}
    />
  );
}
