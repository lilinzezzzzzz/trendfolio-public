import type { QueryClient, QueryKey } from '@tanstack/react-query';

export async function refreshQueries(cache: QueryClient, queryKey: QueryKey) {
  // 失效时若首次读取尚未完成，先取消旧请求，避免复用写入前的结果。
  const filter = { queryKey };
  await cache.cancelQueries(filter);
  await cache.invalidateQueries(filter);
}
