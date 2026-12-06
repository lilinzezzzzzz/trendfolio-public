// 只识别页面资源加载错误，普通接口或运行错误交由错误页处理。
export function isModuleLoadError(error: unknown): boolean {
  return (
    error instanceof Error &&
    /Failed to fetch dynamically imported module|error loading dynamically imported module|Importing a module script failed|Unable to preload CSS|ChunkLoadError|Loading chunk .+ failed/i.test(
      error.message,
    )
  );
}

export async function recoverStalePage(signal: AbortSignal): Promise<boolean> {
  const loadedEntry = document.querySelector<HTMLScriptElement>('script[type="module"][src]')?.src;
  if (!loadedEntry || signal.aborted) return false;
  try {
    // 比较实际入口指纹；应用版本号可能在多次本地构建之间保持不变。
    const response = await fetch(window.location.href, {
      cache: 'no-store',
      headers: { Accept: 'text/html' },
      redirect: 'error',
      signal,
    });
    if (!response.ok || !response.headers.get('content-type')?.includes('text/html')) return false;
    const html = new DOMParser().parseFromString(await response.text(), 'text/html');
    const source = html.querySelector('script[type="module"][src]')?.getAttribute('src');
    if (!source || signal.aborted) return false;
    const latestEntry = new URL(source, response.url);
    if (latestEntry.origin !== window.location.origin || latestEntry.href === loadedEntry)
      return false;
    // 只为同一目标版本自动刷新一次；会话存储不可用时保留手动恢复入口。
    const key = 'trendfolio:page-recovery';
    if (sessionStorage.getItem(key) === latestEntry.href) return false;
    sessionStorage.setItem(key, latestEntry.href);
    window.location.reload();
    return true;
  } catch {
    // 断网、超时或无法核实新版时，不反复刷新，也不将恢复报告为成功。
    return false;
  }
}
