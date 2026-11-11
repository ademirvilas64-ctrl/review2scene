import { Bookmark } from "lucide-react";
import { useState, type MouseEvent } from "react";

import type { CardMark } from "../../api/types";
import { markTime } from "../../lib/operator";
import { useMarkActions } from "./MarkProvider";

/** 书签按钮：点一下标记为入库候选，再点一下取消，不弹确认（PLAN §7.9 v4.12）。 */
export default function MarkButton({
  cardId,
  mark,
  showLabel = false,
}: {
  cardId: number;
  mark: CardMark | undefined;
  /** 详情页：按钮旁边写「已标记 · 张三 · 11-10 14:32」 */
  showLabel?: boolean;
}) {
  const actions = useMarkActions();
  const [busy, setBusy] = useState(false);
  const who = mark ? `${mark.label} · ${markTime(mark.marked_at)}` : "";

  async function toggle(event: MouseEvent) {
    event.preventDefault();
    event.stopPropagation();
    if (busy) return;
    setBusy(true);
    try {
      if (mark) await actions.unmark({ markIds: [mark.id] });
      else await actions.mark([cardId]);
    } finally {
      setBusy(false);
    }
  }

  return (
    <span className="mark-wrap">
      <button
        type="button"
        className={`mark-button${mark ? " on" : ""}`}
        aria-pressed={Boolean(mark)}
        aria-label={mark ? "取消标记" : "标记为入库候选"}
        title={mark ? `已标记 · ${who}（点一下取消）` : "标记为入库候选"}
        disabled={busy}
        onClick={toggle}
      >
        <Bookmark size={16} aria-hidden />
      </button>
      {showLabel && <span className="mark-who">{mark ? `已标记 · ${who}` : "标记为入库候选"}</span>}
    </span>
  );
}
