import type { StrategyDetail } from '@/api/types';

export function strategyExport({
  saved,
  history,
  dirty,
  content,
}: {
  saved: Pick<StrategyDetail, 'id' | 'revision'> | undefined;
  history: number | null;
  dirty: boolean;
  content: string | undefined;
}) {
  if (!content) return null;
  const draft = history === null && (!saved || dirty);
  const suffix = history ?? (draft ? 'draft' : 'v' + saved?.revision);
  const markdown = (draft ? '> 未保存草稿\n\n' : '') + content;
  return {
    download: `${saved?.id ?? 'strategy'}-${suffix}.md`,
    href: 'data:text/markdown;charset=utf-8,' + encodeURIComponent(markdown),
  };
}
