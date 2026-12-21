import type { Page } from '@playwright/test';
import type { components } from '@/types/api.generated';

export const scope = 'a'.repeat(64);

export function mockConnection(page: Page, mode: 'tasks' | 'legacy') {
  const tasks = mode === 'tasks';
  return page.route('**/api/v1/agent/connection', (route) =>
    route.fulfill({
      json: {
        harness: 'codex',
        project_directory: '/synthetic/project',
        task_scope_id: tasks ? scope : null,
        task_submission_enabled: tasks,
      } satisfies components['schemas']['AgentConnection'],
    }),
  );
}
