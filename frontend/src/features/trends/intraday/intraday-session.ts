export function beijingDay(now = new Date()) {
  return now.toLocaleDateString('sv-SE', { timeZone: 'Asia/Shanghai' });
}

export function defaultCutoff(day: string, today: string, latest?: string) {
  return day === today ? '' : (latest ?? '14:57');
}

export function expiresAt(day: string, minute: string) {
  if (minute >= '14:57') return null;
  const next = minute === '11:30' ? '13:00' : minute;
  return Date.parse(`${day}T${next}:00+08:00`) + 60000;
}

export function exactQuote(stamp: string, cutoff: string) {
  return stamp.slice(11, 19) === cutoff + ':00' && /^(?:\.0+)?(?:\+08:00)?$/.test(stamp.slice(19));
}
