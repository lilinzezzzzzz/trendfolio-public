type ToastTone = 'success' | 'info';

type ToastEntry = {
  id: number;
  tone: ToastTone;
  message: string;
};

const DEFAULT_DURATION_MS = 3000;

let nextId = 1;
let entries: ToastEntry[] = [];
const listeners = new Set<() => void>();
const timers = new Map<number, number>();

function notify() {
  for (const listener of listeners) listener();
}

function clearTimer(id: number) {
  const timer = timers.get(id);
  if (timer !== undefined) {
    window.clearTimeout(timer);
    timers.delete(id);
  }
}

function dismiss(id: number) {
  clearTimer(id);
  const next = entries.filter((entry) => entry.id !== id);
  if (next.length === entries.length) return;
  entries = next;
  notify();
}

function scheduleDismiss(id: number) {
  clearTimer(id);
  timers.set(
    id,
    window.setTimeout(() => dismiss(id), DEFAULT_DURATION_MS),
  );
}

function push(tone: ToastTone, message: string) {
  const id = nextId++;
  entries = [...entries, { id, tone, message }];
  notify();
  scheduleDismiss(id);
  return id;
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

function getSnapshot() {
  return entries;
}

export const statusToast = {
  success: (message: string) => push('success', message),
  info: (message: string) => push('info', message),
};

export const statusToastStore = {
  subscribe,
  getSnapshot,
  dismiss,
  pause: clearTimer,
  resume: scheduleDismiss,
};
