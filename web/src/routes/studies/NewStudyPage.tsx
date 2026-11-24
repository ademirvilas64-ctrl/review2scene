import { X } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { api, ApiError } from "../../api/client";
import { useVehicleSearch, useXhsAccount } from "../../api/queries";
import type { VehicleHit } from "../../api/types";
import { useDebounced } from "../../lib/debounce";

type Candidate = Pick<VehicleHit, "seriesid" | "seriesname" | "brand">;

// 口碑时间范围（PLAN §5.1）：0 表示全部
const RANGE_OPTIONS = [1, 2, 3, 4, 5, 6, 7, 8];
const DEFAULT_YEARS = 3;
/** 没研究过的车，结果出来后自动查前几款的口碑数（PLAN §5.1 v4.14） */
const COUNT_TOP = 10;

/** 小红书搜索用的车型名默认「品牌 + 车系名」；车系名已带品牌的不重复加（和后端 default_search_name 一致）。 */
function defaultSearchName(c: Candidate): string {
  const brand = (c.brand || "").trim();
  const name = c.seriesname.trim();
  return !brand || name.startsWith(brand) ? name : `${brand}${name}`;
}

function sinceText(years: number): string {
  const d = new Date();
  d.setFullYear(d.getFullYear() - years);
  return `${d.getFullYear()} 年 ${d.getMonth() + 1} 月 ${d.getDate()} 日`;
}

type CountState = number | "loading" | "error";

/**
 * 没研究过、一周内也没查过口碑数的车：结果出来后逐个去查前 10 款（后端每秒查一款），查到一个填一个。
 * 换了关键词就停下没查完的。
 */
function useReviewCounts(items: VehicleHit[] | undefined): Record<number, CountState> {
  const [counts, setCounts] = useState<Record<number, CountState>>({});
  const known = useRef<Record<number, CountState>>({});
  const todo = (items ?? [])
    .slice(0, COUNT_TOP)
    .filter((x) => !(x.review_count !== null && x.count_fresh))
    .map((x) => x.seriesid);
  const key = todo.join(",");
  useEffect(() => {
    if (!key) return;
    let cancelled = false;
    const put = (id: number, value: CountState | undefined) => {
      const next = { ...known.current };
      if (value === undefined) delete next[id];
      else next[id] = value;
      known.current = next;
      setCounts(next);
    };
    const pending: number[] = [];
    (async () => {
      for (const id of key.split(",").map(Number)) {
        if (cancelled) return;
        const state = known.current[id];
        if (state !== undefined && state !== "error") continue;
        put(id, "loading");
        pending.push(id);
        try {
          const r = await api<{ review_count: number }>(`/api/vehicles/${id}/review-count`, { method: "POST" });
          put(id, r.review_count);
        } catch {
          put(id, "error");
        }
      }
    })();
    return () => {
      cancelled = true;
      // 没查完的「查询中」清掉，下次再查
      for (const id of pending) if (known.current[id] === "loading") put(id, undefined);
    };
  }, [key]);
  return counts;
}

function countText(item: VehicleHit, state: CountState | undefined): string {
  const n = typeof state === "number" ? state : item.review_count;
  if (n !== null && n !== undefined) return `汽车之家 ${n.toLocaleString("zh-CN")} 条`;
  if (state === "loading") return "查询中…";
  return "—";
}

export default function NewStudyPage() {
  const [sp] = useSearchParams();
  const [query, setQuery] = useState(() => sp.get("q") ?? "");
  // Enter / 点「搜索」时不用等防抖
  const [submitted, setSubmitted] = useState<string | null>(null);
  const debounced = useDebounced(query.trim(), 300);
  const q = submitted ?? debounced;
  const search = useVehicleSearch(q);
  const result = q ? search.data : undefined;
  const counts = useReviewCounts(result?.items);
  const [selected, setSelected] = useState<Candidate[]>([]);
  const [initiator, setInitiator] = useState("");
  const [years, setYears] = useState(DEFAULT_YEARS);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [useXhs, setUseXhs] = useState(false);
  const [xhsNames, setXhsNames] = useState<Record<number, string>>({});
  const { data: xhs } = useXhsAccount();
  const xhsReady = xhs?.state === "ok";
  const navigate = useNavigate();

  function handleSearch(e: FormEvent) {
    e.preventDefault();
    setSubmitted(query.trim());
  }

  function changeQuery(value: string) {
    setQuery(value);
    setSubmitted(null);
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
          sources: useXhs && xhsReady ? ["autohome", "xiaohongshu"] : ["autohome"],
          xhs_names: selected.map((s) => (xhsNames[s.seriesid] ?? "").trim() || defaultSearchName(s)),
          initiator: initiator.trim() || null,
          review_years: years,
        },
      });
      navigate(`/studies/${result.id}`);
    } catch (err) {
      setSubmitError(err instanceof ApiError && err.status === 503 && !useXhs
        ? "请先在「设置」页配置抽取模型，再发起研究。"
        : err instanceof Error ? err.message : String(err));
      setSubmitting(false);
    }
  }

  return (
    <main className="page">
      <h1>发起新研究</h1>
      <p className="lead">搜索车型，选择车系，提交后系统自动抓取汽车之家口碑（可加上小红书笔记）并开始抽取体验。</p>

      <section className="section">
        <h2>第一步：搜索并选择车型</h2>
        <form onSubmit={handleSearch} className="row" style={{ marginBottom: 8 }}>
          <input
            value={query}
            onChange={(e) => changeQuery(e.target.value)}
            placeholder="品牌、车系、型号都行，例如：问界、M9、坦克300"
            style={{ maxWidth: 320 }}
            aria-label="搜索车型"
            autoFocus
          />
          <button type="submit" disabled={search.isFetching}>
            {search.isFetching ? "搜索中…" : "搜索"}
          </button>
        </form>
        <p className="meta">输入品牌、车系或型号的一部分就行，拼音也可以；停一下就出结果。</p>
        {selected.length > 0 && (
          <div className="picked-row" aria-label="已选车型">
            <span className="meta">已选</span>
            {selected.map((c) => (
              <button key={c.seriesid} type="button" className="chip on" onClick={() => toggle(c)} aria-label={`取消选择 ${c.seriesname}`}>
                {c.seriesname} <X size={12} aria-hidden="true" />
              </button>
            ))}
          </div>
        )}
        {search.error && q && <div className="error-box">{(search.error as Error).message}</div>}
        {result && result.items.length === 0 && !search.isFetching && (
          <div className="empty-search">
            <p>没找到「{result.query}」。可以试试：</p>
            <ul>
              <li>只输品牌，例如「问界」</li>
              <li>只输型号，例如「M9」</li>
              <li>检查有没有错字，或换成汽车之家上的写法</li>
            </ul>
            {result.suggestions.length > 0 && (
              <p className="row" style={{ gap: 6 }}>
                你是不是要找：
                {result.suggestions.map((x) => (
                  <button key={x.seriesid} type="button" className="chip" onClick={() => changeQuery(x.seriesname)}>
                    {x.seriesname}
                  </button>
                ))}
              </p>
            )}
          </div>
        )}
        {result && result.items.length > 0 && (
          <table className={`result-table vehicle-table${search.isPlaceholderData ? " stale" : ""}`}>
            <thead>
              <tr><th /><th>车系</th><th>品牌</th><th>状态</th><th>口碑数</th></tr>
            </thead>
            <tbody>
              {result.items.map((c) => {
                const checked = selected.some((s) => s.seriesid === c.seriesid);
                return (
                  <tr key={c.seriesid} onClick={() => toggle(c)} style={{ cursor: "pointer" }} className={checked ? "highlight-row" : ""}>
                    {/* 点勾选框时别再冒泡到整行，否则选了又被行的点击取消 */}
                    <td><input type="checkbox" checked={checked} onChange={() => toggle(c)} onClick={(e) => e.stopPropagation()} aria-label={`选择 ${c.seriesname}`} /></td>
                    <td>
                      {c.seriesname}
                      {c.studied && <span className="tag tag-blue vehicle-studied">研究过</span>}
                      {c.reason && <span className="meta vehicle-reason">{c.reason}</span>}
                    </td>
                    <td>{c.brand}</td>
                    <td className={c.on_sale ? "" : "meta"}>{c.on_sale ? "在售" : "停售"}</td>
                    <td className="meta">{countText(c, counts[c.seriesid])}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
        {result && result.total > result.items.length && (
          <p className="meta">还有 {result.total - result.items.length} 款没列出，输入更完整的名字缩小范围。</p>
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
            <label htmlFor="use-xhs">小红书</label>
            <div>
              <label className="row" style={{ gap: 6 }}>
                <input
                  id="use-xhs" type="checkbox" style={{ width: "auto" }}
                  checked={useXhs && xhsReady} disabled={!xhsReady}
                  onChange={(e) => setUseXhs(e.target.checked)}
                />
                同时抓小红书笔记
              </label>
              {xhs && !xhsReady && (
                <p className="meta">
                  小红书账号{xhs.state_label}，暂时不能勾选。请到 <Link to="/settings">设置</Link> 页扫码绑定。
                </p>
              )}
              {xhs && xhsReady && (
                <p className="meta">
                  今天还剩 {xhs.remaining} 篇笔记详情额度（每天 {xhs.daily_cap} 篇，每款车最多 {xhs.max_notes_per_vehicle} 篇）。
                  已抓过的笔记不重抓、不占额度。
                </p>
              )}
              {useXhs && xhsReady && selected.map((s) => {
                const name = xhsNames[s.seriesid] ?? defaultSearchName(s);
                const base = name.trim() || defaultSearchName(s);
                return (
                  <div key={s.seriesid} style={{ marginTop: 8 }}>
                    <span className="row" style={{ gap: 6 }}>
                      <span className="meta">{s.seriesname} 搜索用的车型名</span>
                      <input
                        value={name} maxLength={40} style={{ maxWidth: 180 }}
                        onChange={(e) => setXhsNames((prev) => ({ ...prev, [s.seriesid]: e.target.value }))}
                      />
                    </span>
                    <p className="meta">
                      将搜 {xhs.scene_words.length + 1} 个词：{[base, ...xhs.scene_words.map((w) => `${base} ${w}`)].join("、")}
                    </p>
                  </div>
                );
              })}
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
