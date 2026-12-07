import { IconExternalOpen } from '@douyinfe/semi-icons';

import { IconActionButton, type IconActionAppearance } from '@/components/icon-action-button';

type CodexAppLinkProps = IconActionAppearance & { label?: string } & (
    | { conversationId: string; projectDirectory?: never }
    | { conversationId?: never; projectDirectory: string }
  );

export function CodexAppLink({
  conversationId,
  projectDirectory,
  label = '在 Codex App 中打开',
  ...appearance
}: CodexAppLinkProps) {
  const href =
    conversationId === undefined
      ? `codex://threads/new?${new URLSearchParams({ path: projectDirectory })}`
      : `codex://threads/${encodeURIComponent(conversationId)}`;

  return (
    <IconActionButton
      {...appearance}
      label={label}
      href={href}
      icon={<IconExternalOpen aria-hidden />}
    />
  );
}
