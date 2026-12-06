import { Button } from '@douyinfe/semi-ui';
import { useEffect, useRef } from 'react';
import { useRouteError } from 'react-router-dom';

import { Section } from '@/components/content-section';
import { clientConfig } from '@/config';
import { isModuleLoadError, recoverStalePage } from '@/lib/page-recovery';

export function RootErrorBoundary() {
  return (
    <main className="app-main">
      <PageErrorBoundary />
    </main>
  );
}

export function PageErrorBoundary() {
  const error = useRouteError();
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    heading.current?.focus();
    if (!isModuleLoadError(error)) return;
    const controller = new AbortController();
    const timeout = setTimeout(
      () => controller.abort(),
      clientConfig.request_timeout_seconds * 1000,
    );
    void recoverStalePage(controller.signal).finally(() => clearTimeout(timeout));
    return () => {
      controller.abort();
      clearTimeout(timeout);
    };
  }, [error]);
  return (
    <Section className="page-recovery">
      <h1 ref={heading} tabIndex={-1}>
        页面暂时无法加载
      </h1>
      <p className="secondary-text">
        {isModuleLoadError(error)
          ? '页面可能已更新，或本地服务暂时不可用。请重新加载页面后继续。'
          : '显示此页面时发生错误，请重新加载页面；若仍无法使用，可先返回标的中心。'}
      </p>
      <div className="recovery-actions">
        <Button theme="solid" onClick={() => window.location.reload()}>
          重新加载页面
        </Button>
        <a className="action-link" href="/">
          返回标的中心
        </a>
      </div>
    </Section>
  );
}
