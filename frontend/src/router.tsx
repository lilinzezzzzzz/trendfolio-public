import { createBrowserRouter, Outlet } from 'react-router-dom';

import AppLayout from '@/components/layout/app-layout';
import { PageErrorBoundary, RootErrorBoundary } from '@/components/page-error-boundary';
import { Loading } from '@/components/query-state';
import { LegacyTargetRoute } from '@/features/data-center/legacy-target-route';

export const router = createBrowserRouter([
  {
    path: '/',
    Component: AppLayout,
    ErrorBoundary: RootErrorBoundary,
    hydrateFallbackElement: <Loading />,
    children: [
      {
        // 同步布局承接错误，页面模块本身加载失败时也能显示恢复入口。
        Component: Outlet,
        ErrorBoundary: PageErrorBoundary,
        children: [
          {
            index: true,
            lazy: async () => ({
              Component: (await import('@/features/data-center/target-list-page')).default,
            }),
          },
          {
            path: 'data',
            Component: LegacyTargetRoute,
          },
          {
            path: 'data/:symbol',
            Component: LegacyTargetRoute,
          },
          {
            path: 'research',
            Component: LegacyTargetRoute,
          },
          {
            path: 'targets/:symbol',
            lazy: async () => ({
              Component: (await import('@/features/data-center/target-detail-page')).default,
            }),
          },
          {
            path: 'strategy',
            lazy: async () => ({
              Component: (await import('@/features/strategies/strategies-page')).default,
            }),
          },
          {
            path: 'strategy/:strategyId',
            lazy: async () => ({
              Component: (await import('@/features/strategies/strategy-detail-page')).default,
            }),
          },
          {
            path: 'chat',
            lazy: async () => ({
              Component: (await import('@/features/chat/project-chats-page')).default,
            }),
          },
          {
            path: 'chat/conversations/:conversationId?',
            lazy: async () => ({
              Component: (await import('@/features/chat/project-conversation-page')).default,
            }),
          },
          {
            path: 'chat/temporary',
            lazy: async () => ({
              Component: (await import('@/features/chat/chat-page')).default,
            }),
          },
          {
            path: 'settings',
            lazy: async () => ({
              Component: (await import('@/features/settings/settings-page')).default,
            }),
          },
          {
            path: '*',
            element: (
              <div className="surface-card not-found-card">
                <h1>页面不存在</h1>
                <p className="secondary-text">
                  当前地址没有对应的研究页面，可返回标的中心继续浏览。
                </p>
                <a href="/" className="action-link">
                  返回标的中心
                </a>
              </div>
            ),
          },
        ],
      },
    ],
  },
]);
