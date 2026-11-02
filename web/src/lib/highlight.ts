/**
 * 高亮切片（PLAN §7.5、§10.4）。
 *
 * - 只按后端给出的位置切片，前端不做字符串搜索。位置是 UTF-16 下标，正好是 JS 字符串的下标。
 * - 把文本按所有引文的起止位置切成片段；每个片段记下覆盖它的引文，按优先级选一个着色，
 *   引文起点处的片段带上角标。
 * - 渲染时片段全部作为文本节点输出（React 默认转义），不用 innerHTML。
 */

export interface Span {
  start: number; // UTF-16 下标，含
  end: number; // UTF-16 下标，不含
  key: string; // 节点键：ctx / exp / r1 … / counter
  role: string; // 节点角色：情境 触点 体验 原因 影响 对照 应对
  label: string; // 角标文字：原因① / 体验 …
  kind?: "support" | "counter";
}

export interface Segment {
  text: string;
  start: number;
  end: number;
  spans: Span[]; // 覆盖这一段的全部引文
  top: Span | null; // 着色用的那一个
  badges: Span[]; // 从这一段开头起始的引文
}

/** 同一句话命中多个节点时的着色优先级：原因 > 体验 > 影响 > 应对 > 对照 > 触点 > 情境 */
export const ROLE_PRIORITY = ["原因", "体验", "影响", "应对", "对照", "触点", "情境"];

export function byPriority(a: Span, b: Span): number {
  const ra = ROLE_PRIORITY.indexOf(a.role);
  const rb = ROLE_PRIORITY.indexOf(b.role);
  return (ra < 0 ? 99 : ra) - (rb < 0 ? 99 : rb) || a.start - b.start || b.end - a.end;
}

export function segment(text: string, spans: Span[]): Segment[] {
  const len = text.length;
  const valid = spans.filter((s) => s.start >= 0 && s.end <= len && s.start < s.end);
  const cuts = new Set<number>([0, len]);
  for (const s of valid) {
    cuts.add(s.start);
    cuts.add(s.end);
  }
  const points = [...cuts].sort((a, b) => a - b);
  const out: Segment[] = [];
  for (let i = 0; i < points.length - 1; i++) {
    const a = points[i];
    const b = points[i + 1];
    const covering = valid.filter((s) => s.start <= a && s.end >= b).sort(byPriority);
    out.push({
      text: text.slice(a, b),
      start: a,
      end: b,
      spans: covering,
      top: covering[0] ?? null,
      badges: valid.filter((s) => s.start === a).sort(byPriority),
    });
  }
  return out;
}

/** 某条引文覆盖到的片段拼回来的文字（测试和"上一处 / 下一处"定位用）。 */
export function spanText(segments: Segment[], span: Span): string {
  return segments
    .filter((seg) => seg.start >= span.start && seg.end <= span.end)
    .map((seg) => seg.text)
    .join("");
}
