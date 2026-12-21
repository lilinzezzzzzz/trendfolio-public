import type { Page } from '@playwright/test';
import type { components } from '@/types/api.generated';

export function mockEmptyConversation(
  page: Page,
  conversation: components['schemas']['AgentConversation'],
) {
  return page.route('**/api/v1/agent/conversations/' + conversation.id, (route) =>
    route.fulfill({
      json: {
        conversation,
        messages: [],
        next_cursor: null,
      } satisfies components['schemas']['AgentConversationHistory'],
    }),
  );
}
