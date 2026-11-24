import { useVirtualizer } from "@tanstack/react-virtual";
import { useEffect, useMemo, useRef } from "react";
import type { EvidenceItem } from "../../api/types";
import Highlighter, { ROLE_CLASS, type HlSpan } from "./Highlighter";

/**
 * 口碑列表（PLAN §7.5 左栏）：平台标记、车型、款型、日期、脱敏昵称；命中句及前后约 30 字，命中处高亮；
 * 最后是这条口碑命中的拆招标签。用虚拟滚动，上百条也流畅；滚到底自动加载下一页。
 */
function Row({ item, selected, active, counter, onSelect }: {
  item: EvidenceItem;
  selected: boolean;
  active: string | null;
  counter: boolean;
  onSelect: () => void;
}) {
  const spans: HlSpan[] = useMemo(
    () => item.snippet.marks.map((m) => ({
      ...m, label: counter ? "反向" : m.label, kind: counter ? ("counter" as const) : ("support" as const),
    })),
    [item, counter],
  );
  return (
    <button type="button" className={`ev-row${selected ? " selected" : ""}`} onClick={onSelect} aria-selected={selected}>
      <span className="ev-row-head">
        <span className={`tag platform-tag platform-${item.platform_key}`}>{item.platform}</span>{" "}
        <b>{item.vehicle}</b> {item.spec || (item.platform_key === "xiaohongshu" ? "款型不详" : "")}
      </span>
      <span className="meta">
        {item.date ?? "日期不详"} · {item.nickname}
        {item.snippet.section ? ` · ${item.snippet.section}${item.snippet.score ? ` ${item.snippet.score} 分` : ""}` : ""}
      </span>
      <span className="ev-snippet">
        {item.snippet.lead && "…"}
        <Highlighter text={item.snippet.text} spans={spans} active={active} />
        {item.snippet.tail && "…"}
      </span>
      <span className="ev-hits">
        {item.hits.map((h) => (
          <span key={h.key} className={`hit-chip role-${ROLE_CLASS[h.role] ?? "other"}`}>{counter ? h.role || "反向" : h.label}</span>
        ))}
      </span>
    </button>
  );
}

export default function EvidenceList({
  items,
  selected,
  active,
  counter,
  hasMore,
  loading,
  onSelect,
  onLoadMore,
}: {
  items: EvidenceItem[];
  selected: number | null;
  active: string | null;
  counter: boolean;
  hasMore: boolean;
  loading: boolean;
  onSelect: (reviewId: number) => void;
  onLoadMore: () => void;
}) {
  const parentRef = useRef<HTMLDivElement>(null);
  const virtualizer = useVirtualizer({
    count: items.length + (hasMore ? 1 : 0),
    getScrollElement: () => parentRef.current,
    estimateSize: () => 136,
    overscan: 6,
  });
  const virtualItems = virtualizer.getVirtualItems();
  const lastIndex = virtualItems.length ? virtualItems[virtualItems.length - 1].index : -1;

  useEffect(() => {
    if (hasMore && !loading && lastIndex >= items.length - 1) onLoadMore();
  }, [hasMore, loading, lastIndex, items.length, onLoadMore]);

  const selectedIndex = items.findIndex((it) => it.review_id === selected);
  useEffect(() => {
    if (selectedIndex >= 0) virtualizer.scrollToIndex(selectedIndex, { align: "auto" });
  }, [selectedIndex, virtualizer]);

  return (
    <div ref={parentRef} className="ev-list" aria-label="指向这张卡的口碑">
      <div className="ev-list-inner" style={{ height: virtualizer.getTotalSize() }}>
        {virtualItems.map((vi) => {
          const item = items[vi.index];
          return (
            <div
              key={vi.key}
              data-index={vi.index}
              ref={virtualizer.measureElement}
              className="ev-slot"
              style={{ transform: `translateY(${vi.start}px)` }}
            >
              {item ? (
                <Row
                  item={item}
                  selected={item.review_id === selected}
                  active={active}
                  counter={counter}
                  onSelect={() => onSelect(item.review_id)}
                />
              ) : (
                <div className="ev-loading meta">加载更多…</div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
