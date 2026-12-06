import { clientConfig } from '@/config';
import { readSessionToken } from '@/lib/session-token';

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly requestId?: string;

  constructor(message: string, status: number, code: string, requestId?: string) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.requestId = requestId;
  }
}

export async function readApiResponse<T>(
  path: string,
  read: (response: Response) => Promise<T>,
  { useSessionToken = true, ...init }: RequestInit & { useSessionToken?: boolean } = {},
): Promise<T> {
  const signal = init.signal;
  if (signal?.aborted) throw signal.reason;
  const controller = new AbortController();
  const cancel = () => controller.abort(signal?.reason);
  signal?.addEventListener('abort', cancel, { once: true });
  const timeout = setTimeout(() => controller.abort(), clientConfig.request_timeout_seconds * 1000);
  const headers = new Headers(init.headers);
  if (!headers.has('Accept')) headers.set('Accept', 'application/json');
  if (init.body && !headers.has('Content-Type')) headers.set('Content-Type', 'application/json');
  const token = useSessionToken ? readSessionToken() : '';
  if (token) headers.set('Authorization', `Bearer ${token}`);
  try {
    const response = await fetch(`/api/v1${path}`, { ...init, headers, signal: controller.signal });
    if (!response.ok) {
      const body: unknown = await response.json().catch(() => null);
      const error = body as { message?: unknown; code?: unknown; request_id?: unknown } | null;
      throw new ApiError(
        typeof error?.message === 'string' ? error.message : `请求失败（HTTP ${response.status}）`,
        response.status,
        typeof error?.code === 'string' ? error.code : 'HTTP_ERROR',
        typeof error?.request_id === 'string' ? error.request_id : undefined,
      );
    }
    return await read(response);
  } catch (error) {
    if (signal?.aborted) throw error;
    if (error instanceof ApiError) throw error;
    throw new ApiError(
      controller.signal.aborted ? '请求超时，请稍后重试' : '无法连接后端，请确认服务已启动',
      0,
      controller.signal.aborted ? 'TIMEOUT' : 'NETWORK_ERROR',
    );
  } finally {
    clearTimeout(timeout);
    signal?.removeEventListener('abort', cancel);
  }
}

export function api<T>(
  path: string,
  init?: RequestInit & { useSessionToken?: boolean },
): Promise<T> {
  return readApiResponse(
    path,
    async (response) => {
      const body: unknown = await response.json().catch(() => null);
      if (body === null) throw new ApiError('接口未返回有效 JSON', response.status, 'INVALID_JSON');
      return body as T;
    },
    init,
  );
}

export function retryQuery(failures: number, error: Error): boolean {
  if (error.name === 'AbortError' || failures >= clientConfig.query_retry_attempts) return false;
  if (!(error instanceof ApiError)) return false;
  return error.status === 0
    ? clientConfig.retry_network_errors
    : error.status >= clientConfig.retry_min_status;
}
