import { Suspense, useEffect, useRef, useState } from 'react';
import { Outlet, ScrollRestoration, useLocation } from 'react-router-dom';
import { IconClose, IconMenu, IconSidebar } from '@douyinfe/semi-icons';
import { Button, Layout, SideSheet } from '@douyinfe/semi-ui';

import { AppSidebar } from '@/components/layout/app-sidebar';
import { ConnectionStatus } from '@/components/layout/connection-status';
import { Loading } from '@/components/query-state';
import { useIsMobile } from '@/hooks/use-mobile';
import { applicationInfo } from '@/config';

import styles from './app-layout.module.css';

const FOCUSABLE_SELECTOR =
  'button:not([disabled]), a[href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

export default function AppLayout() {
  const location = useLocation();
  const mobile = useIsMobile();
  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const shell = useRef<HTMLDivElement>(null);
  const drawer = useRef<HTMLDivElement>(null);
  const main = useRef<HTMLElement>(null);
  const mobileToggle = useRef<HTMLButtonElement>(null);
  const restoreMobileFocus = useRef(false);
  const previous = useRef(location.pathname);

  useEffect(() => {
    if (previous.current !== location.pathname) {
      previous.current = location.pathname;
      if (!main.current?.contains(document.activeElement))
        main.current?.focus({ preventScroll: true });
    }
  }, [location.pathname]);

  useEffect(() => {
    const active = mobile && mobileOpen;
    const background = shell.current;
    if (background) background.inert = active;
    if (!active) return;

    const frame = requestAnimationFrame(() => {
      const container = drawer.current;
      const dialog = container?.closest<HTMLElement>('[role="dialog"]');
      dialog?.setAttribute('aria-modal', 'true');
      const firstFocusable = container?.querySelector<HTMLElement>(FOCUSABLE_SELECTOR);
      firstFocusable?.focus();
    });

    function onKeyDown(event: KeyboardEvent) {
      if (event.defaultPrevented) return;
      if (event.key === 'Escape') {
        event.preventDefault();
        restoreMobileFocus.current = true;
        setMobileOpen(false);
        return;
      }
      if (event.key !== 'Tab') return;
      const container = drawer.current;
      if (!container) return;
      const focusables = Array.from(
        container.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR),
      ).filter((element) => element.offsetParent !== null);
      const first = focusables[0];
      const last = focusables[focusables.length - 1];
      if (!first || !last) return;
      const current = document.activeElement;
      if (event.shiftKey) {
        if (current === first || !container.contains(current)) {
          event.preventDefault();
          last.focus();
        }
      } else if (current === last || !container.contains(current)) {
        event.preventDefault();
        first.focus();
      }
    }

    window.addEventListener('keydown', onKeyDown);
    return () => {
      cancelAnimationFrame(frame);
      window.removeEventListener('keydown', onKeyDown);
      if (background) background.inert = false;
    };
  }, [mobile, mobileOpen]);

  function closeMobileNavigation() {
    restoreMobileFocus.current = true;
    setMobileOpen(false);
  }

  function handleMobileNavigate() {
    restoreMobileFocus.current = false;
    setMobileOpen(false);
  }

  return (
    <>
      <div ref={shell}>
        <Layout className="app-shell" tagName="div" hasSider={!mobile}>
          <a href="#main-content" className="skip-link">
            跳转到主要内容
          </a>
          <ScrollRestoration
            getKey={(loc) =>
              loc.pathname === '/' || loc.pathname === '/strategy'
                ? loc.pathname + loc.search
                : loc.key
            }
          />
          {!mobile && (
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
                  onClick={(event) => {
                    if (mobile) {
                      mobileToggle.current = event.currentTarget;
                      setMobileOpen(true);
                    } else {
                      setCollapsed((current) => !current);
                    }
                  }}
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
          </Layout>
        </Layout>
      </div>
      {mobile && (
        <SideSheet
          placement="left"
          aria-label="主导航"
          className={styles.mobileNavigation}
          width="min(296px, 90vw)"
          visible={mobileOpen}
          closable={false}
          headerStyle={{ display: 'none' }}
          onCancel={closeMobileNavigation}
          afterVisibleChange={(visible) => {
            if (!visible && restoreMobileFocus.current) {
              restoreMobileFocus.current = false;
              mobileToggle.current?.focus();
            }
          }}
          footer={null}
        >
          <div ref={drawer}>
            <div className={styles.mobileNavHeader}>
              <strong>{applicationInfo.title}</strong>
              <Button
                theme="borderless"
                type="tertiary"
                size="small"
                icon={<IconClose aria-hidden />}
                aria-label="关闭"
                onClick={closeMobileNavigation}
              />
            </div>
            <AppSidebar hideBrand onNavigate={handleMobileNavigate} />
          </div>
        </SideSheet>
      )}
    </>
  );
}
