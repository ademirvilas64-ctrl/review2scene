import { NavLink } from "react-router";

/**
 * 一项研究的页签（PLAN §7.11 v4.17）：Idea（默认）→ 主题总览 → 车主体验；研究过程并在主题总览最上面。
 * v4.14 及以前的研究第一个是「场景卡」。
 */
export default function StudyTabs({
  studyId,
  cardCount,
  ideas,
  experiences,
}: {
  studyId: number;
  cardCount?: number;
  ideas?: boolean;
  experiences?: number;
}) {
  const base = `/studies/${studyId}`;
  return (
    <nav className="study-tabs" aria-label="研究页面">
      {ideas ? (
        <NavLink to={`${base}/ideas`}>Idea{cardCount ? ` ${cardCount}` : ""}</NavLink>
      ) : (
        <NavLink to={`${base}/cards`}>场景卡{cardCount ? ` ${cardCount}` : ""}</NavLink>
      )}
      <NavLink to={`${base}/themes`}>主题总览</NavLink>
      <NavLink to={`${base}/experiences`}>车主体验{experiences ? ` ${experiences.toLocaleString("zh-CN")}` : ""}</NavLink>
    </nav>
  );
}
