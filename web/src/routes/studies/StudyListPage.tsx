import { Link, useSearchParams } from "react-router";
import { useEffect, useState } from "react";
import { api } from "../../api/client";
import { useStudySearch } from "../../api/queries";
import { useDebounced } from "../../lib/debounce";
import { useScrollMemory } from "../../lib/scrollMemory";

type Study = {
  id: number;
  short_id: string;
  initiator: string | null;
  series_ids: number[];
  series: string[];
  sources: string[];
  status: string;
  card_count: number;
  error_summary: string | null;
  created_at: string;
  review_range: string;
};

/** 一次最多合并查看几个研究（和 app/api/merged.py 的 MAX_STUDIES 一致） */
const MERGE_MAX = 20;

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
  // 勾选几个研究合并查看（PLAN §7.10 v4.12）：只有出了卡的能勾
  const [picked, setPicked] = useState<Set<number>>(new Set());

  useEffect(() => {
    api<Study[]>("/api/studies")
      .then(setStudies)
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, []);

  // 搜索（PLAN §10.3 v4.14）：车型按车型搜索的规则，另按编号、发起人；关键词写进链接
  const [sp, setSp] = useSearchParams();
  const [keyword, setKeyword] = useState(() => sp.get("q") ?? "");
  const q = useDebounced(keyword.trim(), 200);
  useEffect(() => {
    if ((sp.get("q") ?? "") !== q) setSp(q ? { q } : {}, { replace: true });
  }, [q, sp, setSp]);
  const found = useStudySearch(q);
  const matched = q && found.data ? new Set(found.data.ids) : null;
  const shown = matched ? studies.filter((s) => matched.has(s.id)) : studies;
  useScrollMemory(!loading && (!q || Boolean(found.data)));

  const chosen = studies.filter((s) => picked.has(s.id)).sort((a, b) => a.id - b.id);
  const cards = chosen.reduce((n, s) => n + s.card_count, 0);

  function toggle(id: number) {
    setPicked((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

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
        <div className="list-search">
          <input
            type="search"
            value={keyword}
            onChange={(e) => setKeyword(e.target.value)}
            placeholder="搜车型、品牌、研究编号或发起人"
            aria-label="搜索研究"
          />
          {matched && <span className="meta">匹配 {shown.length} 个 / 共 {studies.length} 个</span>}
        </div>
      )}
      {studies.some((s) => s.card_count > 0) && (
        <p className="meta">想把几个研究的场景卡放在一起看：勾选左边的方框，再点底部的「合并查看」。</p>
      )}
      {matched && shown.length === 0 && (
        <div className="empty-search">
          <p>没有和「{q}」对得上的研究。</p>
          <p style={{ marginTop: 8 }}>
            <Link className="button" to={`/studies/new?${new URLSearchParams({ q })}`}>用「{q}」发起新研究 →</Link>
          </p>
        </div>
      )}
      {shown.length > 0 && (
        <table className="result-table">
          <thead>
            <tr>
              <th className="col-check" aria-label="勾选合并查看" />
              <th>编号</th>
              <th>车型</th>
              <th>口碑范围</th>
              <th>发起人</th>
              <th>场景卡</th>
              <th>状态</th>
              <th>时间</th>
            </tr>
          </thead>
          <tbody>
            {shown.map((s) => (
              <tr key={s.id}>
                <td className="col-check">
                  <input
                    type="checkbox"
                    className="study-check"
                    checked={picked.has(s.id)}
                    disabled={s.card_count === 0}
                    onChange={() => toggle(s.id)}
                    aria-label={`勾选研究 ${s.short_id}`}
                    title={s.card_count === 0 ? "这个研究还没有场景卡，不能合并查看" : "勾选后可以和别的研究合并查看"}
                  />
                </td>
                <td><Link to={`/studies/${s.id}`}>{s.short_id}</Link></td>
                <td>{s.series.join("、")}</td>
                <td className="meta">{s.review_range}</td>
                <td>{s.initiator || "—"}</td>
                <td>{s.card_count > 0 ? <Link to={`/studies/${s.id}/cards`}>{s.card_count} 张</Link> : "—"}</td>
                <td>
                  <span className={s.status === "failed" ? "fail" : s.status === "done" ? "pass" : ""}>{STATUS_LABEL[s.status] ?? s.status}</span>
                  {s.error_summary && <div className="meta">{s.error_summary}</div>}
                </td>
                <td className="meta">{new Date(s.created_at).toLocaleString("zh-CN")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {chosen.length > 0 && (
        <div className="merge-bar">
          <span>已选 <b>{chosen.length}</b> 个研究 · 共 <b>{cards}</b> 张卡</span>
          {chosen.length < 2 ? (
            <span className="meta">再勾一个研究就可以合并查看</span>
          ) : chosen.length > MERGE_MAX ? (
            <span className="fail">一次最多合并 {MERGE_MAX} 个研究，请少勾几个</span>
          ) : (
            <Link className="button" to={`/cards?studies=${chosen.map((s) => s.id).join(",")}`}>合并查看</Link>
          )}
          <button className="secondary" onClick={() => setPicked(new Set())}>清空勾选</button>
        </div>
      )}
    </main>
  );
}
