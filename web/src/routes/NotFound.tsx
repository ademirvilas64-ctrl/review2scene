import { Link } from "react-router";

export default function NotFound() {
  return (
    <main className="page">
      <h1>页面不存在</h1>
      <p className="lead">
        <Link to="/">返回首页</Link>
      </p>
    </main>
  );
}
