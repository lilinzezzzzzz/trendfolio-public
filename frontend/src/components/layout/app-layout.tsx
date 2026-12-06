import { Suspense, useEffect, useRef, useState } from 'react';
import { Outlet, ScrollRestoration, useLocation } from 'react-router-dom';
import { IconMenu, IconSidebar } from '@douyinfe/semi-icons';
import { Button, Layout, Modal } from '@douyinfe/semi-ui';

import { AppSidebar } from '@/components/layout/app-sidebar';
import { ConnectionStatus } from '@/components/layout/connection-status';
import { Loading } from '@/components/query-state';
import { useIsMobile } from '@/hooks/use-mobile';
import { applicationInfo } from '@/config';
import styles from './app-layout.module.css';

export default function AppLayout() {
  const location = useLocation();
  const mobile = useIsMobile();
  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const main = useRef<HTMLElement>(null);
  const previous = useRef(location.pathname);

  useEffect(() => {
    if (previous.current !== location.pathname) {
      previous.current = location.pathname;
      if (!main.current?.contains(document.activeElement))
        main.current?.focus({ preventScroll: true });
    }
  }, [location.pathname]);

  return (
    <Layout className="app-shell" tagName="div" hasSider={!mobile}>
      <a href="#main-content" className="skip-link">
        跳转到主要内容
      </a>
      <ScrollRestoration
        getKey={(loc) =>
          loc.pathname === '/' || loc.pathname === '/strategy' ? loc.pathname + loc.search : loc.key
        }
      />
      {mobile ? (
        <Modal
          title="主导航"
          className="mobile-navigation"
          width="min(296px, 90vw)"
          height="100%"
          visible={mobileOpen}
          onCancel={() => setMobileOpen(false)}
          footer={null}
        >
          <AppSidebar onNavigate={() => setMobileOpen(false)} />
        </Modal>
      ) : (
        <Layout.Sider className="app-sider">
          <AppSidebar collapsed={collapsed} />
        </Layout.Sider>
      )}
      <Layout className="app-column" tagName="div">
        <Layout.Header className="app-header">
          <div className="app-header-start">
            <Button
              theme="borderless"
              type="tertiary"
              size="large"
              icon={mobile ? <IconMenu aria-hidden /> : <IconSidebar aria-hidden />}
              onClick={() => (mobile ? setMobileOpen(true) : setCollapsed((current) => !current))}
              aria-label="切换导航"
              aria-haspopup={mobile ? 'dialog' : undefined}
              aria-expanded={mobile ? mobileOpen : !collapsed}
              aria-controls={mobile ? undefined : 'app-navigation'}
            />
            {mobile && <strong>{applicationInfo.title}</strong>}
          </div>
          <ConnectionStatus />
        </Layout.Header>
        <Layout.Content className="app-content" tagName="div">
          <main ref={main} id="main-content" tabIndex={-1} className="app-main">
            <Suspense fallback={<Loading />}>
              <Outlet />
            </Suspense>
          </main>
        </Layout.Content>
        <Layout.Footer className={styles.footer}>
          趋势规则未经样本外回测，研究结果仅供参考。
        </Layout.Footer>
      </Layout>
    </Layout>
  );
}
