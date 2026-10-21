import { useEffect, useRef, useState } from "react";
import { useParams } from "react-router";
import { api } from "../../api/client";

type Progress = {
  id: number;
  short_id: string;
  status: string;
  created_at: string;
  reviews_fetched: number;
  reviews_extracted: number;
  tasks: Record<string, Record<string, number>>;
};

type Experience = {
  extraction_id: number;
  show_id: string;
  spec_name: string | null;
  syear: number | null;
  post_time: string | null;
  series_id: number;
  autohome_url: string;
  polarity: string;
  touchpoint: string;
  share_signal?: string;
  context?: { who?: string[]; where?: string; stage_hint?: string };
  nodes?: { role: string; text: string; quote: string }[];
};

const POLARITY_OPTIONS = ["全部", "好评", "值得分享", "不满", "不及预期"];
const POLARITY_CLASS: Record<string, string> = { "好评": "pass", "值得分享": "pass", "不满": "fail", "不及预期": "fail" };
const NODE_COLORS: Record<string, string> = {
  "情境": "#6e6e73", "触点": "#273cd9", "体验": "#1d1d1f",
  "原因": "#515157", "影响": "#a9323a", "对照": "#6e6e73", "应对": "#515157",
};

function BreakdownNodes({ nodes }: { nodes: Experience["nodes"] }) {
  if (!nodes?.length) return null;
  return (
    <ol style={{ margin: "8px 0 0", paddingLeft: 0, listStyle: "none", display: "flex", flexDirection: "column", gap: 4 }}>
      {nodes.map((n, i) => (
        <li key={i} style={{ display: "flex", gap: 8, alignItems: "flex-start" }}>
          <span className="tag" style={{ color: NODE_COLORS[n.role] ?? "#1d1d1f", flexShrink: 0 }}>{n.role}</span>
          <span style={{ fontSize: "var(--fs-small)" }}>
            {n.text}
            {n.quote && <q style={{ marginLeft: 6, color: "var(--color-text-secondary)", fontStyle: "italic" }}>{n.quote}</q>}
          </span>
        </li>
      ))}
    </ol>
  );
}

export default function StudyDetailPage() {
  const { id } = useParams<{ id: string }>();
  const [progress, setProgress] = useState<Progress | null>(null);
  const [exps, setExps] = useState<Experience[]>([]);
  const [total, setTotal] = useState(0);
  const [polarity, setPolarity] = useState("全部");
  const [offset, setOffset] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const timer = useRef<number | null>(null);
  const LIMIT = 50;

  async function loadProgress() {
    try {
      const p = await api<Progress>(`/api/studies/${id}/progress`);
      setProgress(p);
      return p.status;
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  async function loadExps(pol: string, off: number) {
    setLoading(true);
    try {
      const params = new URLSearchParams({ limit: String(LIMIT), offset: String(off) });
      if (pol !== "全部") params.set("polarity", pol);
      const result = await api<{ total: number; items: Experience[] }>(`/api/studies/${id}/experiences?${params}`);
      setExps(result.items);
      setTotal(result.total);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadProgress();
    loadExps(polarity, 0);
    // 轮询进度（进行中时每 3 秒）
    timer.current = window.setInterval(async () => {
      const status = await loadProgress();
      if (status !== "running") {
        window.clearInterval(timer.current!);
        loadExps(polarity, 0);
      }
    }, 3000);
    return () => { if (timer.current) window.clearInterval(timer.current); };
  }, [id]);

  function changePolarity(pol: string) {
    setPolarity(pol);
    setOffset(0);
    loadExps(pol, 0);
  }

  function changePage(dir: 1 | -1) {
    const next = Math.max(0, offset + dir * LIMIT);
    setOffset(next);
    loadExps(polarity, next);
  }

  const p = progress;
  return (
    <main className="page">
      <h1>{p?.short_id ?? `研究 #${id}`}</h1>
      {error && <div className="error-box">{error}</div>}
      {p && (
        <section className="section" style={{ paddingTop: 0 }}>
          <dl className="kv">
            <div style={{ display: "contents" }}><dt>状态</dt><dd>{p.status}</dd></div>
            <div style={{ display: "contents" }}><dt>已抓取口碑</dt><dd>{p.reviews_fetched} 条</dd></div>
            <div style={{ display: "contents" }}><dt>已抽取</dt><dd>{p.reviews_extracted} 条</dd></div>
            <div style={{ display: "contents" }}><dt>发起时间</dt><dd>{new Date(p.created_at).toLocaleString("zh-CN")}</dd></div>
          </dl>
        </section>
      )}

      <section className="section">
        <div className="section-head">
          <h2>体验列表 {total > 0 && <span className="hint">（共 {total} 条）</span>}</h2>
          <div className="row">
            {POLARITY_OPTIONS.map((opt) => (
              <button
                key={opt}
                className={polarity === opt ? "" : "secondary"}
                onClick={() => changePolarity(opt)}
                style={{ padding: "4px 10px", fontSize: "var(--fs-small)" }}
              >{opt}</button>
            ))}
          </div>
        </div>

        {loading && <p className="hint">加载中…</p>}
        {!loading && exps.length === 0 && <p className="hint">暂无数据，采集和抽取完成后会出现在这里。</p>}

        <div style={{ display: "flex", flexDirection: "column", gap: 16, marginTop: 12 }}>
          {exps.map((exp) => (
            <div key={exp.extraction_id} style={{ border: "1px solid var(--color-line)", borderRadius: 8, padding: "14px 16px" }}>
              <div className="row" style={{ marginBottom: 6, flexWrap: "wrap" }}>
                <span className={`tag-blue ${POLARITY_CLASS[exp.polarity] ?? ""}`}>{exp.polarity}</span>
                <strong style={{ fontSize: "var(--fs-body)" }}>{exp.touchpoint}</strong>
                {exp.share_signal && exp.share_signal !== "无" && <span className="tag">{exp.share_signal}</span>}
                <span className="meta" style={{ marginLeft: "auto" }}>
                  {exp.spec_name} {exp.syear ? `${exp.syear}款` : ""} · {exp.post_time ?? ""}
                  <a href={exp.autohome_url} target="_blank" rel="noopener noreferrer" style={{ marginLeft: 8 }}>原文↗</a>
                </span>
              </div>
              {exp.context && (
                <p className="meta" style={{ margin: "0 0 4px" }}>
                  {[exp.context.who?.join("、"), exp.context.where, exp.context.stage_hint].filter(Boolean).join(" · ")}
                </p>
              )}
              <BreakdownNodes nodes={exp.nodes} />
            </div>
          ))}
        </div>

        {total > LIMIT && (
          <div className="row" style={{ marginTop: 16 }}>
            <button className="secondary" onClick={() => changePage(-1)} disabled={offset === 0}>上一页</button>
            <span className="hint">{offset + 1}–{Math.min(offset + LIMIT, total)} / {total}</span>
            <button className="secondary" onClick={() => changePage(1)} disabled={offset + LIMIT >= total}>下一页</button>
          </div>
        )}
      </section>
    </main>
  );
}
