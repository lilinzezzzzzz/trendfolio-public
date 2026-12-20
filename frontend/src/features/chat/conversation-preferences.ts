import { useState } from 'react';

export const widthOptions = (
  [
    { value: 'narrow', label: '窄' },
    { value: 'standard', label: '标准' },
    { value: 'full', label: '铺满' },
  ] as const
).map((option) => ({ ...option, showTick: false }));
type ConversationWidth = (typeof widthOptions)[number]['value'];
const conversationWidthKey = 'trendfolio.conversation-width';

function isConversationWidth(value: unknown): value is ConversationWidth {
  return widthOptions.some((option) => option.value === value);
}

function readConversationWidth(): ConversationWidth {
  try {
    const saved = localStorage.getItem(conversationWidthKey);
    if (isConversationWidth(saved)) return saved;
  } catch {
    // 浏览器存储受限时使用默认宽度。
  }
  return 'standard';
}

export function useConversationWidth() {
  const [width, setWidth] = useState(readConversationWidth);

  function changeWidth(value: unknown) {
    if (!isConversationWidth(value)) return;
    setWidth(value);
    try {
      localStorage.setItem(conversationWidthKey, value);
    } catch {
      // 存储失败仍保留本页选择。
    }
  }

  return { width, changeWidth };
}
