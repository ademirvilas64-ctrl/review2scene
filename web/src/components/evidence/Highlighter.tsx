import { useMemo } from "react";
import { segment, type Span } from "../../lib/highlight";

/** 高亮渲染（PLAN §7.5、§10.4）：只按后端给的位置切片；全部作为文本节点输出，不用 innerHTML。 */

export const ROLE_CLASS: Record<string, string> = {
  情境: "ctx",
  触点: "tp",
  体验: "exp",
  原因: "why",
  影响: "imp",
  对照: "cmp",
  应对: "cope",
  洞察: "ins",
};

export interface HlSpan extends Span {
  hit?: number; // 阅读器里"上一处 / 下一处"的序号
}

export default function Highlighter({
  text,
  spans,
  active,
  current,
}: {
  text: string;
  spans: HlSpan[];
  active?: string | null; // 选中的拆招节点：其他高亮淡化
  current?: number | null; // 当前定位到的那一处
}) {
  const segments = useMemo(() => segment(text, spans), [text, spans]);
  return (
    <>
      {segments.map((seg) => {
        if (!seg.top) return <span key={seg.start}>{seg.text}</span>;
        const top = seg.top as HlSpan;
        const dim = !!active && !seg.spans.some((s) => s.key === active);
        const isCurrent = current != null && (seg.spans as HlSpan[]).some((s) => s.hit === current);
        const startHits = (seg.badges as HlSpan[]).map((b) => b.hit).filter((h): h is number => h !== undefined);
        const cls = [
          "hl",
          `hl-${ROLE_CLASS[top.role] ?? "other"}`,
          top.kind === "counter" ? "hl-counter" : "",
          dim ? "hl-dim" : "",
          isCurrent ? "hl-current" : "",
        ]
          .filter(Boolean)
          .join(" ");
        return (
          <span key={seg.start} className={cls} data-hit={startHits.length ? Math.min(...startHits) : undefined}>
            {/* 反向声音的引文都叫 counter，同一句被两个节点引用时起止也一样，键里带上序号才不重复 */}
            {seg.badges.map((b, i) => (
              <sup key={`${b.key}-${b.start}-${b.end}-${i}`} className="hl-badge" aria-hidden="true">
                {b.label}
              </sup>
            ))}
            {seg.text}
          </span>
        );
      })}
    </>
  );
}
