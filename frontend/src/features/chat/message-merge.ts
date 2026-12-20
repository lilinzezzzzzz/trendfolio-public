import type { AgentStreamUpdate } from '@/api/agent/conversations';
import type { AgentMessage } from '@/api/agent/stream';

// 最新页在前，每页内部已按时间正序排列。分页边界重叠时以新页的内容为准。
export function indexHistory(pages: readonly { messages: AgentMessage[] }[] = []) {
  const saved = new Map<string, AgentMessage>();
  for (const page of pages.slice().reverse()) {
    for (const message of page.messages) saved.set(message.id, message);
  }
  return saved;
}

export function mergeMessages(saved: ReadonlyMap<string, AgentMessage>, live: AgentMessage[]) {
  return [...saved.values(), ...live.filter((message) => !saved.has(message.id))];
}

export function applyStreamUpdate(current: AgentMessage[], event: AgentStreamUpdate) {
  const id = event.type === 'message' ? event.message.id : event.message_id;
  const index = current.findIndex((entry) => entry.id === id);
  const update: AgentMessage =
    event.type === 'message'
      ? event.message
      : { id, role: 'assistant', text: (current[index]?.text ?? '') + event.text };
  if (index < 0) return [...current, update];
  const next = current.slice();
  next[index] = update;
  return next;
}
