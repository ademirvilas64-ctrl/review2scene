import { NavLink } from "react-router";

/** 研究页、主题总览、场景卡列表之间的页签（PLAN §10.3 v4.8）。 */
export default function StudyTabs({ studyId, cardCount }: { studyId: number; cardCount?: number }) {
  const base = `/studies/${studyId}`;
  return (
    <nav className="study-tabs" aria-label="研究页面">
      <NavLink to={base} end>研究进度与体验</NavLink>
      <NavLink to={`${base}/themes`}>主题总览</NavLink>
      <NavLink to={`${base}/cards`}>场景卡{cardCount ? ` ${cardCount}` : ""}</NavLink>
    </nav>
  );
}
