import { expect, type APIRequestContext } from '@playwright/test';
import { syntheticTargets } from './synthetic-targets';

const chinaDate = () =>
  new Intl.DateTimeFormat('sv-SE', {
    timeZone: 'Asia/Shanghai',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).format(new Date());

export async function seedResearchData({ request }: { request: APIRequestContext }) {
  const days: string[] = [];
  const today = chinaDate();
  const cursor = new Date(`${today}T00:00:00Z`);
  while (days.length < 420) {
    cursor.setUTCDate(cursor.getUTCDate() - 1);
    if (cursor.getUTCDay() > 0 && cursor.getUTCDay() < 6)
      days.push(cursor.toISOString().slice(0, 10));
  }
  days.reverse();
  for (const { symbol, price: base } of syntheticTargets) {
    const bars = (['raw', 'qfq'] as const).flatMap((adjustment) =>
      days.map((trade_date, index) => ({
        trade_date,
        adjustment,
        open: (base + index / 100).toFixed(6),
        close: (base + index / 100).toFixed(6),
        high: (base + index / 100 + 0.02).toFixed(6),
        low: (base + index / 100 - 0.02).toFixed(6),
        volume: String(1000 + index * 10),
      })),
    );
    const response = await request.post(`/api/v1/market/${symbol}/import`, {
      data: { source: 'synthetic-e2e-only', bars },
    });
    expect(response.status()).toBe(200);
  }
  const calendar = await request.put('/api/v1/calendar', {
    data: {
      source: 'synthetic-weekdays-e2e-only',
      coverage_start: days[0],
      coverage_end: today,
      sessions: days,
    },
  });
  expect(calendar.status()).toBe(200);
}
