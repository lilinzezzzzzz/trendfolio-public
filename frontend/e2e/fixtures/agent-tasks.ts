import type { Page } from '@playwright/test';
import { scope } from './agent-connection';
import type { components } from '@/types/api.generated';

type Task = components['schemas']['AgentTaskSnapshot'];
export type TaskRequest = components['schemas']['AgentTaskSubmission'];

export function installReceipt(
  page: Page,
  key: string,
  receipt: Pick<TaskRequest, 'task_scope_id' | 'client_request_id'>,
) {
  return page.addInitScript(
    ({ key, receipt }) => sessionStorage.setItem(key, JSON.stringify(receipt)),
    { key, receipt },
  );
}

export function taskSnapshot(
  fields: Pick<
    Task,
    'task_id' | 'task_scope_id' | 'conversation_id' | 'status' | 'created_at' | 'last_seq'
  > &
    Partial<Task>,
): Task {
  return {
    cancel_requested: false,
    error_code: null,
    error_message: null,
    updated_at: fields.created_at,
    ...fields,
  };
}

export const threadId = '11111111-1111-4111-8111-111111111111';
export const taskId = '22222222-2222-4222-8222-222222222222';
export const followUpTaskId = '33333333-3333-4333-8333-333333333333';
export const taskRoute = '/chat/conversations';
export const receiptKey = 'trendfolio.agent-task.new';

export const completed = Object.freeze(
  taskSnapshot({
    task_id: taskId,
    task_scope_id: scope,
    conversation_id: threadId,
    status: 'succeeded',
    created_at: '2026-12-06T08:00:00Z',
    updated_at: '2026-12-06T08:00:01Z',
    last_seq: 3,
  }),
);

export const running = Object.freeze({
  ...completed,
  status: 'running',
  last_seq: 1,
  conversation_id: null,
} satisfies Task);

export const cancelled = Object.freeze({
  ...completed,
  status: 'cancelled',
  conversation_id: null,
} satisfies Task);

export const taskUrl = `${taskRoute}?task=${taskId}`;
export const snapshotPath = `**/api/v1/agent/tasks/${taskId}`;
export const eventsPath = `${snapshotPath}/events?*`;

export function stateLine(task: Task) {
  return JSON.stringify({ type: 'state', seq: task.last_seq, task }) + '\n';
}
