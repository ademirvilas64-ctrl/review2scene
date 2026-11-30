import { NavLink } from "react-router";

/**
 * 研究页、主题总览、场景卡列表之间的页签（PLAN §10.3 v4.8）。
 * v4.15：出座舱 idea 的研究里「场景卡」改名 Idea，指向 Idea 页。
 */
export default function StudyTabs({ studyId, cardCount, ideas }: { studyId: number; cardCount?: number; ideas?: boolean }) {
  const base = `/studies/${studyId}`;
  return (
    <nav className="study-tabs" aria-label="研究页面">
      <NavLink to={base} end>研究进度与体验</NavLink>
      <NavLink to={`${base}/themes`}>主题总览</NavLink>
      {ideas ? (
        <NavLink to={`${base}/ideas`}>Idea{cardCount ? ` ${cardCount}` : ""}</NavLink>
      ) : (
        <NavLink to={`${base}/cards`}>场景卡{cardCount ? ` ${cardCount}` : ""}</NavLink>
      )}
    </nav>
  );
}
