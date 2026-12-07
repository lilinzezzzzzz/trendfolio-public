import { IconComment, IconList, IconSetting, IconChecklistStroked } from '@douyinfe/semi-icons';

export const codexNavigationItem = { to: '/chat', label: 'Codex 对话', icon: IconComment } as const;

export const navigationItems = [
  { to: '/', label: '标的中心', icon: IconList },
  { to: '/strategy', label: '策略中心', icon: IconChecklistStroked },
  codexNavigationItem,
  { to: '/settings', label: '本地设置', icon: IconSetting },
] as const;

export function currentNavigation(pathname: string) {
  return navigationItems.find((item) =>
    item.to === '/'
      ? pathname === '/' || pathname.startsWith('/targets/')
      : pathname === item.to || pathname.startsWith(`${item.to}/`),
  );
}
