/** 给人看的时间（v4.16）：今天 17:36 / 昨天 09:02 / 3 天前 / 11-07 / 2025-11-07；鼠标停上去看完整时间（fullTime）。 */

function pad(n: number): string {
  return String(n).padStart(2, "0");
}

function dayStart(d: Date): number {
  return new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
}

export function relativeTime(iso: string, now: Date = new Date()): string {
  const t = new Date(iso);
  if (Number.isNaN(t.getTime())) return "";
  const days = Math.round((dayStart(now) - dayStart(t)) / 86_400_000);
  const hm = `${pad(t.getHours())}:${pad(t.getMinutes())}`;
  if (days <= 0) return `今天 ${hm}`;
  if (days === 1) return `昨天 ${hm}`;
  if (days < 7) return `${days} 天前`;
  const md = `${pad(t.getMonth() + 1)}-${pad(t.getDate())}`;
  return t.getFullYear() === now.getFullYear() ? md : `${t.getFullYear()}-${md}`;
}

export function fullTime(iso: string): string {
  const t = new Date(iso);
  return Number.isNaN(t.getTime()) ? "" : t.toLocaleString("zh-CN");
}
