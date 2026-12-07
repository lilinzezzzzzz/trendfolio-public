import { IconPlus } from '@douyinfe/semi-icons';

import { IconActionButton, type IconActionAppearance } from '@/components/icon-action-button';

type AddButtonProps = IconActionAppearance & { label: string } & (
    | { to: string; state?: unknown; onClick?: never; disabled?: never }
    | { to?: never; state?: never; onClick: () => void; disabled?: boolean }
  );

export function AddButton({ type = 'primary', ...props }: AddButtonProps) {
  return <IconActionButton {...props} type={type} icon={<IconPlus aria-hidden />} />;
}
