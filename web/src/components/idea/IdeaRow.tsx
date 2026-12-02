import type { MouseEvent } from "react";
import type { CardFace, CardMark } from "../../api/types";
import { ideaDirection } from "../../lib/ideas";
import MarkButton from "../marks/MarkButton";

/**
 * 一条座舱 idea（PLAN §7.11 v4.15）：一个长条，两栏。
 * 左栏「用户需求」：加粗的短标题，下面一两句说明，再下面一行小字是 3.0 方向、证据（有故事 / 只有线索 · N 位车主）和车型；
 * 右栏「车主原声」（v4.17，原来是解决方案）：最多 2 条，只铺高亮部分，逐字，段与段之间「…」；每条最多 3 行；最右边是书签。
 * v4.16：整条都能点（书签、勾选框除外），点了在右侧抽屉里打开；勾选导出时点长条是勾选。
 */
export default function IdeaRow({
  idea,
  href,
  mark,
  active,
  selectable,
  selected,
  onToggle,
  onOpen,
  source,
  fullNo,
}: {
  idea: CardFace;
  /** 这条 idea 的网址（列表加抽屉），中键、右键「在新标签页打开」用 */
  href: string;
  mark?: CardMark;
  /** 抽屉里正在看的这条 */
  active?: boolean;
  selectable?: boolean;
  selected?: boolean;
  onToggle?: () => void;
  onOpen: () => void;
  /** 合并查看：这条 idea 来自哪个研究 */
  source?: { text: string; title: string };
  fullNo?: boolean;
}) {
  const vehicles = idea.vehicles.map((v) => v.name);
  const evidence = idea.evidence_level === "story" ? "有故事" : "只有线索";

  function click(e: MouseEvent) {
    // 书签、勾选框、链接自己处理；选中文字、按着 ⌘ / Ctrl 在新标签页打开时不当成点击
    if ((e.target as HTMLElement).closest("button, input, label, select")) return;
    if (e.metaKey || e.ctrlKey || e.shiftKey || window.getSelection()?.toString()) return;
    if (selectable) onToggle?.();
    else onOpen();
  }

  return (
    <article
      className={`idea-row${selected ? " selected" : ""}${mark ? " marked" : ""}${active ? " active" : ""}`}
      data-card={idea.no}
      onClick={click}
    >
      <div className="idea-need">
        {source && <div className="cf-source" title={source.title}>{source.text}</div>}
        <h3 className="idea-title">
          {selectable && (
            <input
              type="checkbox"
              className="cf-check"
              checked={!!selected}
              onChange={onToggle}
              aria-label={`选择 ${idea.title}`}
            />
          )}
          <a
            href={href}
            onClick={(e) => {
              if (e.metaKey || e.ctrlKey || e.shiftKey || e.button !== 0) return;
              e.preventDefault();
            }}
          >
            {idea.title}
          </a>
        </h3>
        <p className="idea-text">{idea.need || idea.insight}</p>
        <p className="idea-meta">
          <span className="tag" title="3.0 方向">{ideaDirection(idea)}</span>
          <span className={`idea-evidence ${idea.evidence_level === "story" ? "story" : "clue"}`}
            title={idea.evidence_level === "story" ? "至少一位车主讲了具体的时刻和卡点" : "需求清楚，但车主说的人和时刻少"}>
            {evidence}
          </span>
          <span>{idea.owner_count} 位车主{idea.owner_count === 1 ? " · 孤例" : ""}</span>
          {vehicles.length > 0 && (
            <span title={vehicles.join("、")}>
              {vehicles.length > 2 ? `${vehicles.slice(0, 2).join("、")} 等 ${vehicles.length} 款` : vehicles.join("、")}
            </span>
          )}
          <span className="meta">{fullNo ? idea.no : idea.short}</span>
        </p>
      </div>
      <div className="idea-voices">
        {(idea.voice_preview ?? []).map((v, i) => {
          const text = v.pieces.join(" … ");
          return (
            <div className="idea-voice" key={i}>
              <p className="idea-voice-text" title={text}>「{text}」</p>
              <p className="idea-voice-src">{v.platform === "小红书" && v.title ? `小红书笔记《${v.title}》` : `${v.vehicle} · ${v.platform}`}</p>
            </div>
          );
        })}
      </div>
      <div className="idea-mark">
        <MarkButton cardId={idea.id} mark={mark} />
      </div>
    </article>
  );
}
