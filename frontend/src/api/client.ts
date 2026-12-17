import { clientConfig } from '../config';
import { readSessionToken } from '../lib/session-token';

export interface ApiErrorDetail {
  readonly field: string;
  readonly message: string;
}

export type HttpMethod = 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';

export type ApiPath = `/api/${string}`;

export interface RequestOptions {
  readonly method?: HttpMethod;
  readonly body?: unknown;
  readonly headers?: Readonly<Record<string, string>>;
  readonly signal?: AbortSignal;
  readonly timeoutSeconds?: number;
  readonly useSessionToken?: boolean;
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly requestId?: string;
  readonly traceId?: string;
  readonly details: readonly ApiErrorDetail[];

  constructor(
    message: string,
    status: number,
    code: string,
    requestId?: string,
    details: readonly ApiErrorDetail[] = [],
    traceId?: string,
  ) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.requestId = requestId;
    this.traceId = traceId;
    this.details = details;
  }
}

const TRACEPARENT_PATTERN = /^[0-9a-f]{2}-([0-9a-f]{32})-[0-9a-f]{16}-[0-9a-f]{2}(?:$|-)/;
const ZERO_TRACE_ID = '0'.repeat(32);

function extractTraceIdFromHeaders(headers: Headers): string | undefined {
  const header = headers.get('traceparent')?.trim();
  if (!header) return undefined;
  const match = TRACEPARENT_PATTERN.exec(header);
  const traceId = match?.[1];
  return traceId && traceId !== ZERO_TRACE_ID ? traceId : undefined;
}

function parseErrorDetails(value: unknown): readonly ApiErrorDetail[] {
  if (!Array.isArray(value)) return [];
  const details: ApiErrorDetail[] = [];
  for (const entry of value) {
    if (
      typeof entry === 'object' &&
      entry !== null &&
      typeof (entry as Record<string, unknown>).field === 'string' &&
      typeof (entry as Record<string, unknown>).message === 'string'
    ) {
      details.push({
        field: (entry as Record<string, string>).field as string,
        message: (entry as Record<string, string>).message as string,
      });
    }
  }
  return details;
}

function toApiError(response: Response, body: unknown): ApiError {
  const record = typeof body === 'object' && body !== null ? (body as Record<string, unknown>) : {};
  const message =
    typeof record.message === 'string' ? record.message : `请求失败（HTTP ${response.status}）`;
  const code = typeof record.code === 'string' ? record.code : 'HTTP_ERROR';
  const traceId =
    typeof record.trace_id === 'string'
      ? record.trace_id
      : extractTraceIdFromHeaders(response.headers);
  const requestId =
    typeof record.request_id === 'string'
      ? record.request_id
      : response.headers.get('x-request-id')?.trim() || traceId;
  const details = parseErrorDetails(record.details);
  return new ApiError(message, response.status, code, requestId, details, traceId);
}

function assertValidTimeout(timeoutSeconds: number | undefined): number {
  if (timeoutSeconds !== undefined && (!Number.isFinite(timeoutSeconds) || timeoutSeconds <= 0)) {
    throw new RangeError('timeoutSeconds 必须是大于 0 的有限数值');
  }
  return (timeoutSeconds ?? clientConfig.request_timeout_seconds) * 1000;
}

export function parseJsonResponse(response: Response, rawText: string): unknown {
  const traceId = extractTraceIdFromHeaders(response.headers);
  const requestId = response.headers.get('x-request-id')?.trim() || traceId;
  if (!rawText.trim()) {
    throw new ApiError(
      '接口未返回有效 JSON',
      response.status,
      'INVALID_JSON',
      requestId,
      [],
      traceId,
    );
  }
  try {
    return JSON.parse(rawText) as unknown;
  } catch {
    throw new ApiError(
      '接口未返回有效 JSON',
      response.status,
      'INVALID_JSON',
      requestId,
      [],
      traceId,
    );
  }
}

async function executeRequest<T>(
  url: string,
  read: (response: Response) => Promise<T>,
  {
    useSessionToken = true,
    timeoutSeconds,
    ...init
  }: RequestInit & { useSessionToken?: boolean; timeoutSeconds?: number } = {},
): Promise<T> {
  const timeoutMs = assertValidTimeout(timeoutSeconds);
  const signal = init.signal;
  if (signal?.aborted) throw signal.reason;

  const controller = new AbortController();
  const cancel = () => controller.abort(signal?.reason);
  signal?.addEventListener('abort', cancel, { once: true });
  const timeout = setTimeout(() => controller.abort(), timeoutMs);

  const headers = new Headers(init.headers);
  if (!headers.has('Accept')) headers.set('Accept', 'application/json');
  if (init.body && !headers.has('Content-Type')) headers.set('Content-Type', 'application/json');
  const token = useSessionToken ? readSessionToken() : '';
  if (token && !headers.has('Authorization')) headers.set('Authorization', `Bearer ${token}`);

  try {
    const response = await fetch(url, { ...init, headers, signal: controller.signal });
    if (!response.ok) {
      const errorBody: unknown = await response.json().catch(() => null);
      throw toApiError(response, errorBody);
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

/**
 * 发起 `/api/v1` 前缀的请求并通过自定义回调读取响应体（如流式 NDJSON）。
 * 需要传入完整 `/api/...` 路径时请使用 `requestJSON` / `requestVoid` / `getJSON` / `sendJSON`。
 */
export function readApiResponse<T>(
  path: string,
  read: (response: Response) => Promise<T>,
  init: RequestInit & { useSessionToken?: boolean; timeoutSeconds?: number } = {},
): Promise<T> {
  return executeRequest(`/api/v1${path}`, read, init);
}

/** 发起自动拼接 `/api/v1` 前缀的 JSON 请求。 */
export function api<T>(
  path: string,
  init?: RequestInit & { useSessionToken?: boolean; timeoutSeconds?: number },
): Promise<T> {
  return readApiResponse(
    path,
    async (response) => parseJsonResponse(response, await response.text()) as T,
    init,
  );
}

function performRequest<T>(
  path: ApiPath,
  options: RequestOptions,
  read: (response: Response) => Promise<T>,
): Promise<T> {
  const {
    method = 'GET',
    body,
    headers: extraHeaders,
    signal,
    timeoutSeconds,
    useSessionToken = true,
  } = options;
  const headers = new Headers();
  if (extraHeaders) {
    for (const [key, value] of Object.entries(extraHeaders)) {
      headers.set(key, value);
    }
  }
  const serializedBody = body !== undefined ? JSON.stringify(body) : undefined;
  return executeRequest(path, read, {
    method,
    headers,
    body: serializedBody,
    signal,
    timeoutSeconds,
    useSessionToken,
  });
}

type JsonRequestPath<T> = [T] extends [void] ? never : ApiPath;

/**
 * 发起要求返回有效 JSON 响应体的完整 `/api/...` 路径请求（不自动拼接 `/api/v1`，与 `api()` 区分）。
 * 204 No Content 或无响应体操作请使用 `requestVoid`。
 */
export function requestJSON<T>(path: JsonRequestPath<T>, options: RequestOptions = {}): Promise<T> {
  return performRequest(
    path,
    options,
    async (response) => parseJsonResponse(response, await response.text()) as T,
  );
}

/**
 * 发起允许空响应体（如 204 No Content）的完整 `/api/...` 路径请求（不自动拼接 `/api/v1`），
 * 仍支持 JSON body 序列化与统一错误解析。
 */
export async function requestVoid(path: ApiPath, options: RequestOptions = {}): Promise<void> {
  await performRequest(path, options, async () => undefined);
}

/** 发起完整 `/api/...` 路径的 GET JSON 请求（不自动拼接 `/api/v1`，与 `api()` 区分）。 */
export function getJSON<T>(path: JsonRequestPath<T>, signal?: AbortSignal): Promise<T> {
  return requestJSON<T>(path, { method: 'GET', signal });
}

/**
 * 发起返回 JSON 响应体的完整 `/api/...` 路径写请求（不自动拼接 `/api/v1`）；
 * 无响应体（如 204）的写操作请使用 `requestVoid`。
 */
export function sendJSON<TResponse, TBody = unknown>(
  path: JsonRequestPath<TResponse>,
  method: Exclude<HttpMethod, 'GET'>,
  body?: TBody,
  options: Omit<RequestOptions, 'method' | 'body'> = {},
): Promise<TResponse> {
  return requestJSON<TResponse>(path, { ...options, method, body });
}

export function retryQuery(failures: number, error: Error): boolean {
  if (error.name === 'AbortError' || failures >= clientConfig.query_retry_attempts) return false;
  if (!(error instanceof ApiError)) return false;
  return error.status === 0
    ? clientConfig.retry_network_errors
    : error.status >= clientConfig.retry_min_status;
}
