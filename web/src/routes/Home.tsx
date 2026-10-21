import { Link } from "react-router";

export default function Home() {
  return (
    <main className="page">
      <h1>口碑场景工坊</h1>
      <p className="lead">输入车型，抓取车主口碑，产出智能座舱场景卡。</p>
      <section className="section">
        <div className="row">
          <Link to="/studies/new">
            <button>发起新研究</button>
          </Link>
          <Link to="/studies">
            <button className="secondary">查看历史研究</button>
          </Link>
        </div>
      </section>
    </main>
  );
}
