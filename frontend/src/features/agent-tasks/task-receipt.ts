import type { AgentTaskRequest } from '@/api/agent/tasks';

export type SubmissionReceipt = Pick<AgentTaskRequest, 'task_scope_id' | 'client_request_id'>;

export function loadReceipt(key: string): SubmissionReceipt | null {
  try {
    const value: unknown = JSON.parse(sessionStorage.getItem(key) ?? 'null');
    if (
      value &&
      typeof value === 'object' &&
      'task_scope_id' in value &&
      typeof value.task_scope_id === 'string' &&
      'client_request_id' in value &&
      typeof value.client_request_id === 'string'
    ) {
      return { task_scope_id: value.task_scope_id, client_request_id: value.client_request_id };
    }
  } catch {
    // 读取失败时仍可浏览。提交前必须能写入回执。
  }
  return null;
}

export function storeReceipt(key: string, receipt: SubmissionReceipt | null) {
  if (receipt)
    sessionStorage.setItem(
      key,
      JSON.stringify({
        task_scope_id: receipt.task_scope_id,
        client_request_id: receipt.client_request_id,
      }),
    );
  else sessionStorage.removeItem(key);
}
