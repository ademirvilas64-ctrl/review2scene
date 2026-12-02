import { Settings } from "lucide-react";
import { Link, NavLink, useLocation } from "react-router";

import { useMarkSummary } from "../api/queries";

/** 顶栏（PLAN §10.3 v4.16）：研究（就是首页）· 入库候选 · 设置。一项研究里面的页面也算在「研究」下。 */
export default function TopBar() {
  const { data: marks } = useMarkSummary();
  const { pathname } = useLocation();
  const inStudies = pathname === "/" || pathname.startsWith("/studies") || pathname === "/cards";
  return (
    <header className="topbar">
      <div className="topbar-inner">
        <Link to="/" className="brand" aria-label="场景找一找首页">
          <img src="/brand/modelbest-logo.svg" alt="面壁智能" />
          <span className="brand-divider" />
          <span className="brand-name">场景找一找</span>
        </Link>
        <nav className="nav">
          <NavLink to="/" end className={() => (inStudies ? "active" : "")}>研究</NavLink>
          <NavLink to="/candidates">
            入库候选
            {marks && marks.total > 0 && (
              <span className="nav-count" aria-label={`已标记 ${marks.total} 条`}>{marks.total}</span>
            )}
          </NavLink>
          <NavLink to="/settings" className="nav-settings">
            <Settings size={14} aria-hidden="true" /> 设置
          </NavLink>
        </nav>
      </div>
    </header>
  );
}
