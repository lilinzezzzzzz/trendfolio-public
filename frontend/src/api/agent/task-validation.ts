import type { components } from '@/types/api.generated';
import { isAgentMessage } from './stream';

export type AgentTask = components['schemas']['AgentTaskSnapshot'];
export type AgentTaskEvent =
  components['schemas']['AgentTaskStateEvent'] | components['schemas']['AgentTaskPreviewEvent'];

export type TaskIdentity = Pick<AgentTask, 'task_id' | 'task_scope_id'> &
  Partial<Pick<AgentTask, 'conversation_id'>>;
export type Subscription = TaskIdentity & Pick<AgentTask, 'last_seq'>;
export type ExpectedTask = Pick<AgentTask, 'task_scope_id'> &
  Partial<Pick<AgentTask, 'task_id' | 'last_seq' | 'conversation_id'>>;

const uuid = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i;
const taskStatuses = new Set<string>([
  'queued',
  'running',
  'succeeded',
  'failed',
  'cancelled',
  'interrupted',
] satisfies AgentTask['status'][]);

export function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

function isTimestamp(value: unknown) {
  if (
    typeof value !== 'string' ||
    !/^\d{4}-\d{2}-\d{2}T(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$/.test(
      value,
    ) ||
    !Number.isFinite(Date.parse(value))
  )
    return false;
  // 单独核对本地日期，避免时区转换跨日，也拒绝被 Date.parse 归一化的 2 月 31 日。
  const date = value.slice(0, 10);
  return new Date(date).toISOString().slice(0, 10) === date;
}

export function isTaskSnapshot(task: unknown, expected: ExpectedTask): task is AgentTask {
  return (
    isRecord(task) &&
    typeof task.last_seq === 'number' &&
    Number.isSafeInteger(task.last_seq) &&
    task.last_seq > 0 &&
    typeof task.task_id === 'string' &&
    (expected.task_id === undefined || task.task_id === expected.task_id) &&
    uuid.test(task.task_id) &&
    typeof task.task_scope_id === 'string' &&
    task.task_scope_id === expected.task_scope_id &&
    /^[0-9a-f]{64}$/.test(task.task_scope_id) &&
    (task.conversation_id === null ||
      (typeof task.conversation_id === 'string' && uuid.test(task.conversation_id))) &&
    (expected.conversation_id == null || task.conversation_id === expected.conversation_id) &&
    typeof task.status === 'string' &&
    taskStatuses.has(task.status) &&
    typeof task.cancel_requested === 'boolean' &&
    (task.error_code === null || typeof task.error_code === 'string') &&
    (task.error_message === null || typeof task.error_message === 'string') &&
    isTimestamp(task.created_at) &&
    isTimestamp(task.updated_at)
  );
}

export function isTaskEvent(value: unknown, subscription: Subscription): value is AgentTaskEvent {
  if (!isRecord(value)) return false;
  if (value.type === 'state') {
    return isTaskSnapshot(value.task, subscription) && value.seq === value.task.last_seq;
  }
  if (
    value.type !== 'preview' ||
    typeof value.version !== 'number' ||
    !Number.isSafeInteger(value.version) ||
    value.version <= 0 ||
    !Array.isArray(value.messages)
  )
    return false;
  const ids = new Set<string>();
  for (const message of value.messages) {
    if (!isAgentMessage(message) || ids.has(message.id)) return false;
    ids.add(message.id);
  }
  return true;
}
