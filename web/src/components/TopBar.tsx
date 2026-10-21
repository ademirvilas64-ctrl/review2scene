import { Link, NavLink } from "react-router";

export default function TopBar() {
  return (
    <header className="topbar">
      <div className="topbar-inner">
        <Link to="/" className="brand" aria-label="口碑场景工坊首页">
          <img src="/brand/modelbest-logo.svg" alt="面壁智能" />
          <span className="brand-divider" />
          <span className="brand-name">口碑场景工坊</span>
        </Link>
        <nav className="nav">
          <NavLink to="/" end>首页</NavLink>
          <NavLink to="/studies">研究</NavLink>
          <NavLink to="/settings">设置</NavLink>
          <NavLink to="/probe">平台检测</NavLink>
        </nav>
      </div>
    </header>
  );
}
