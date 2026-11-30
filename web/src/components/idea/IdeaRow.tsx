import { Link } from "react-router";
import type { CardFace, CardMark } from "../../api/types";
import { firstSolution, ideaDirection, ideaPath } from "../../lib/ideas";
import MarkButton from "../marks/MarkButton";

/**
 * 一条座舱 idea（PLAN §7.11 v4.15）：一个长条，两栏。
 * 左栏「用户需求」：加粗的短标题，下面一两句说明，再下面一行小字是 3.0 方向、证据（有故事 / 只有线索 · N 位车主）和车型；
 * 右栏「解决方案」：第一个解法，最右边是书签。点标题进草稿页。
 */
export default function IdeaRow({
  idea,
  studyId,
  mark,
  selectable,
  selected,
  onToggle,
  source,
  fullNo,
  from,
}: {
  idea: CardFace;
  studyId: number;
  mark?: CardMark;
  selectable?: boolean;
  selected?: boolean;
  onToggle?: () => void;
  /** 合并查看：这条 idea 来自哪个研究 */
  source?: { text: string; title: string };
  fullNo?: boolean;
  /** 从哪个列表点进来的，草稿页的「返回」回到这里 */
  from?: string;
}) {
  const link = ideaPath(studyId, idea.no);
  const vehicles = idea.vehicles.map((v) => v.name);
  const evidence = idea.evidence_level === "story" ? "有故事" : "只有线索";
  return (
    <article
      className={`idea-row${selected ? " selected" : ""}${mark ? " marked" : ""}`}
      data-card={idea.no}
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
          <Link to={link} state={from ? { from } : undefined}>{idea.title}</Link>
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
      <div className="idea-solution">
        <p className="idea-text">{firstSolution(idea)}</p>
        {(idea.solutions?.length ?? 0) > 1 && (
          <p className="meta">另外 {(idea.solutions?.length ?? 1) - 1} 个解法在草稿页</p>
        )}
      </div>
      <div className="idea-mark">
        <MarkButton cardId={idea.id} mark={mark} />
      </div>
    </article>
  );
}
