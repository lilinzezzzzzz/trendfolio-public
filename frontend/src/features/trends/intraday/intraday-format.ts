export function fmt(v: number | null | undefined, digits = 2, suffix = '') {
  if (v == null) return '—';
  const rounded = v.toFixed(digits);
  return (v !== 0 && Number(rounded) === 0 ? v.toPrecision(2) : rounded) + suffix;
}
export const pct = (v?: number | null) => fmt(v, 2, '%');
export const price = (v?: number | null) => fmt(v, 3);
export const ratio = (v?: number | null) => fmt(v, 2, '×');
export const yi = (v: number | null | undefined) => fmt(v == null ? null : v / 1e8);
export const range = (row: { start?: string | null; end?: string | null }) =>
  row.start ? `${row.start}–${row.end}` : '—';

export const periodChange = (row: { change_bp?: number | null }) =>
  pct(row.change_bp == null ? null : row.change_bp / 100);
