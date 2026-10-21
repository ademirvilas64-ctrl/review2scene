import { Link } from "react-router";
import { useEffect, useState } from "react";
import { api } from "../../api/client";

type Study = {
  id: number;
  short_id: string;
  initiator: string | null;
  series_ids: number[];
  sources: string[];
  status: string;
  created_at: string;
};

const STATUS_LABEL: Record<string, string> = {
  pending: "待开始",
  running: "进行中",
  done: "已完成",
  failed: "出错",
};

export default function StudyListPage() {
  const [studies, setStudies] = useState<Study[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api<Study[]>("/api/studies")
      .then(setStudies)
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, []);

  return (
    <main className="page">
      <div className="section-head">
        <h1>研究记录</h1>
        <Link to="/studies/new"><button>+ 新研究</button></Link>
      </div>
      {loading && <p className="hint">加载中…</p>}
      {error && <div className="error-box">{error}</div>}
      {!loading && studies.length === 0 && (
        <p className="hint">还没有研究，点右上角发起第一个。</p>
      )}
      {studies.length > 0 && (
        <table className="result-table">
          <thead>
            <tr>
              <th>编号</th>
              <th>发起人</th>
              <th>来源</th>
              <th>状态</th>
              <th>时间</th>
            </tr>
          </thead>
          <tbody>
            {studies.map((s) => (
              <tr key={s.id}>
                <td><Link to={`/studies/${s.id}`}>{s.short_id}</Link></td>
                <td>{s.initiator || "—"}</td>
                <td>{s.sources.join("、")}</td>
                <td><span className={s.status === "failed" ? "fail" : s.status === "done" ? "pass" : ""}>{STATUS_LABEL[s.status] ?? s.status}</span></td>
                <td className="meta">{new Date(s.created_at).toLocaleString("zh-CN")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </main>
  );
}
