import { useRef, useState, type FormEvent } from "react";
import { useNavigate } from "react-router";
import { api, ApiError } from "../../api/client";

type Candidate = {
  seriesid: number;
  seriesname: string;
  brand: string;
  review_count?: number;
};

// 口碑时间范围（PLAN §5.1）：0 表示全部
const RANGE_OPTIONS = [1, 2, 3, 4, 5, 6, 7, 8];
const DEFAULT_YEARS = 3;

function sinceText(years: number): string {
  const d = new Date();
  d.setFullYear(d.getFullYear() - years);
  return `${d.getFullYear()} 年 ${d.getMonth() + 1} 月 ${d.getDate()} 日`;
}

export default function NewStudyPage() {
  const [query, setQuery] = useState("");
  const [searching, setSearching] = useState(false);
  const [searchError, setSearchError] = useState<string | null>(null);
  const [candidates, setCandidates] = useState<Candidate[]>([]);
  const [selected, setSelected] = useState<Candidate[]>([]);
  const [initiator, setInitiator] = useState("");
  const [years, setYears] = useState(DEFAULT_YEARS);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const navigate = useNavigate();
  const inputRef = useRef<HTMLInputElement>(null);

  async function handleSearch(e: FormEvent) {
    e.preventDefault();
    if (!query.trim()) return;
    setSearching(true);
    setSearchError(null);
    setCandidates([]);
    try {
      const results = await api<Candidate[]>(`/api/vehicles/search?q=${encodeURIComponent(query.trim())}`);
      setCandidates(results);
      if (results.length === 0) setSearchError("未找到相关车系，请尝试其他名称。");
    } catch (err) {
      setSearchError(err instanceof Error ? err.message : String(err));
    } finally {
      setSearching(false);
    }
  }

  function toggle(c: Candidate) {
    setSelected((prev) =>
      prev.some((s) => s.seriesid === c.seriesid)
        ? prev.filter((s) => s.seriesid !== c.seriesid)
        : [...prev, c]
    );
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (selected.length === 0) { setSubmitError("请先选择至少一款车型。"); return; }
    setSubmitting(true);
    setSubmitError(null);
    try {
      const result = await api<{ id: number; short_id: string }>("/api/studies", {
        method: "POST",
        body: {
          series_ids: selected.map((s) => s.seriesid),
          autohome_ids: selected.map((s) => s.seriesid),
          names: selected.map((s) => s.seriesname),
          brands: selected.map((s) => s.brand || ""),
          sources: ["autohome"],
          initiator: initiator.trim() || null,
          review_years: years,
        },
      });
      navigate(`/studies/${result.id}`);
    } catch (err) {
      setSubmitError(err instanceof ApiError && err.status === 503
        ? "请先在「设置」页配置抽取模型，再发起研究。"
        : err instanceof Error ? err.message : String(err));
      setSubmitting(false);
    }
  }

  return (
    <main className="page">
      <h1>发起新研究</h1>
      <p className="lead">搜索车型，选择车系，提交后系统自动抓取汽车之家口碑并开始抽取体验。</p>

      <section className="section">
        <h2>第一步：搜索并选择车型</h2>
        <form onSubmit={handleSearch} className="row" style={{ marginBottom: 16 }}>
          <input
            ref={inputRef}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="例如：坦克300、问界M9"
            style={{ maxWidth: 300 }}
            autoFocus
          />
          <button type="submit" disabled={searching}>
            {searching ? "搜索中…" : "搜索"}
          </button>
        </form>
        {searchError && <div className="error-box">{searchError}</div>}
        {candidates.length > 0 && (
          <table className="result-table">
            <thead>
              <tr><th /><th>车系</th><th>品牌</th><th>本平台已有口碑</th></tr>
            </thead>
            <tbody>
              {candidates.map((c) => {
                const checked = selected.some((s) => s.seriesid === c.seriesid);
                return (
                  <tr key={c.seriesid} onClick={() => toggle(c)} style={{ cursor: "pointer" }} className={checked ? "highlight-row" : ""}>
                    {/* 点勾选框时别再冒泡到整行，否则选了又被行的点击取消 */}
                    <td><input type="checkbox" checked={checked} onChange={() => toggle(c)} onClick={(e) => e.stopPropagation()} /></td>
                    <td>{c.seriesname}</td>
                    <td>{c.brand}</td>
                    <td>{c.review_count ? `已抓过 ${c.review_count} 条` : "—"}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </section>

      {selected.length > 0 && (
        <section className="section">
          <h2>第二步：确认并提交</h2>
          <p className="hint">已选 {selected.length} 款车型：{selected.map((s) => s.seriesname).join("、")}</p>
          <form onSubmit={handleSubmit} className="form-grid" style={{ maxWidth: 480, marginTop: 12 }}>
            <label htmlFor="review-years">口碑时间范围</label>
            <div>
              <select id="review-years" value={years} onChange={(e) => setYears(Number(e.target.value))}>
                <option value={0}>全部</option>
                {RANGE_OPTIONS.map((n) => (
                  <option key={n} value={n}>近 {n} 年</option>
                ))}
              </select>
              <p className="meta">
                {years ? `只用 ${sinceText(years)} 以后发表的口碑。` : "用这款车的全部口碑。"}
                口碑列表仍会翻完，但范围外的口碑不打开详情、不交给模型。
              </p>
            </div>
            <label htmlFor="initiator">发起人（选填）</label>
            <input
              id="initiator"
              value={initiator}
              onChange={(e) => setInitiator(e.target.value)}
              placeholder="填写姓名方便大家区分，不校验"
              maxLength={80}
            />
            <span />
            <div className="row">
              <button type="submit" disabled={submitting}>
                {submitting ? "提交中…" : "提交研究"}
              </button>
              {submitError && <span className="fail">{submitError}</span>}
            </div>
          </form>
        </section>
      )}
    </main>
  );
}
