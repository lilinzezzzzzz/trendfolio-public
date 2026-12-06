import { Link, useLocation, useNavigate } from 'react-router-dom';
import { IconLineChartStroked } from '@douyinfe/semi-icons';
import { Nav } from '@douyinfe/semi-ui';

import { currentNavigation, navigationItems } from '@/components/layout/navigation';
import { applicationInfo } from '@/config';
import styles from './app-sidebar.module.css';

export function AppSidebar({
  collapsed = false,
  onNavigate,
}: {
  collapsed?: boolean;
  onNavigate?: () => void;
}) {
  const { pathname } = useLocation();
  const navigate = useNavigate();
  const current = currentNavigation(pathname);

  return (
    <div className="app-sidebar" data-collapsed={collapsed}>
      <Link
        to="/"
        aria-label={`${applicationInfo.title} 首页`}
        onClick={onNavigate}
        className={styles.brand}
      >
        <span className={styles.brandIcon}>
          <IconLineChartStroked size="large" aria-hidden />
        </span>
        {!collapsed && <strong>{applicationInfo.title}</strong>}
      </Link>
      <nav id="app-navigation" aria-label="主导航">
        <Nav
          isCollapsed={collapsed}
          selectedKeys={current ? [current.to] : []}
          items={navigationItems.map(({ to, label, icon: Icon }) => ({
            itemKey: to,
            text: label,
            icon: <Icon aria-hidden />,
            link: to,
            tabIndex: -1,
            linkOptions: {
              tabIndex: 0,
              'aria-label': label,
              'aria-current': current?.to === to ? 'page' : undefined,
              onClick: (event) => {
                if (
                  event.defaultPrevented ||
                  event.button !== 0 ||
                  event.metaKey ||
                  event.altKey ||
                  event.ctrlKey ||
                  event.shiftKey
                ) {
                  return;
                }
                event.preventDefault();
                onNavigate?.();
                void navigate(to);
              },
            },
          }))}
        />
      </nav>
    </div>
  );
}
