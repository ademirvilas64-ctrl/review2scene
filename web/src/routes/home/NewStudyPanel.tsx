import { X } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router";
import { useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "../../api/client";
import { useVehicleSearch, useXhsAccount } from "../../api/queries";
import type { StudySummary, VehicleHit } from "../../api/types";
import { useMarkActions } from "../../components/marks/MarkProvider";
import { useDebounced } from "../../lib/debounce";
import { studyCounts, studyHome } from "../../lib/library";
import { relativeTime } from "../../lib/time";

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

/**
 * 首页上半部分：发起新研究（PLAN §10.3 v4.16）。①选车型 ②确认并提交 左右并排、一直显示，③一句多久出结果。
 * 车型匹配规则不变（v4.14）；研究过的车写「研究过 N 次」，点了让下面的研究库只看这款车。
 * seed：研究库「在上面发起」带过来的关键词，nonce 变了就填进搜索框。
 */
export default function NewStudyPanel({
  studies,
  seed,
  onShowCar,
}: {
  studies: StudySummary[];
  seed: { q: string; nonce: number };
  onShowCar: (seriesId: number, name: string) => void;
}) {
  const [query, setQuery] = useState(seed.q);
  // Enter 时不用等防抖
  const [submitted, setSubmitted] = useState<string | null>(null);
  const debounced = useDebounced(query.trim(), 300);
  const q = submitted ?? debounced;
  const search = useVehicleSearch(q);
  const result = q ? search.data : undefined;
  const counts = useReviewCounts(result?.items);
  const actions = useMarkActions();
  const [selected, setSelected] = useState<Candidate[]>([]);
  const [initiator, setInitiator] = useState(actions.name);
  const [purpose, setPurpose] = useState("");
  const [years, setYears] = useState(DEFAULT_YEARS);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [useXhs, setUseXhs] = useState(false);
  const [xhsNames, setXhsNames] = useState<Record<number, string>>({});
  const { data: xhs } = useXhsAccount();
  const xhsReady = xhs?.state === "ok";
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const inputRef = useRef<HTMLInputElement>(null);
  const studied = studyCounts(studies);

  useEffect(() => {
    if (!seed.nonce) return;
    setQuery(seed.q);
    setSubmitted(null);
    inputRef.current?.focus();
    inputRef.current?.scrollIntoView({ block: "center", behavior: "smooth" });
  }, [seed]);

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

  // 已选的车最近做过的研究：提示一行，不拦
  const recent = selected
    .map((c) => ({ car: c, study: studies.find((s) => s.series_ids.includes(c.seriesid) && s.status === "done") }))
    .filter((x): x is { car: Candidate; study: StudySummary } => Boolean(x.study));

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (selected.length === 0) return;
    setSubmitting(true);
    setSubmitError(null);
    try {
      const name = initiator.trim();
      const result = await api<{ id: number; short_id: string }>("/api/studies", {
        method: "POST",
        body: {
          series_ids: selected.map((s) => s.seriesid),
          autohome_ids: selected.map((s) => s.seriesid),
          names: selected.map((s) => s.seriesname),
          brands: selected.map((s) => s.brand || ""),
          sources: useXhs && xhsReady ? ["autohome", "xiaohongshu"] : ["autohome"],
          xhs_names: selected.map((s) => (xhsNames[s.seriesid] ?? "").trim() || defaultSearchName(s)),
          initiator: name || null,
          purpose: purpose.trim() || null,
          review_years: years,
        },
      });
      if (name && name !== actions.name) actions.saveName(name);
      void queryClient.invalidateQueries({ queryKey: ["studies"] });
      navigate(`/studies/${result.id}/process`);
    } catch (err) {
      setSubmitError(err instanceof ApiError && err.status === 503
        ? "平台还没配好模型，请联系管理员到「设置」里配置。"
        : err instanceof Error ? err.message.replace(/^\d{3} /, "") : String(err));
      setSubmitting(false);
    }
  }

  return (
    <section className="starter" aria-label="发起新研究">
      <div className="starter-pick">
        <h2 className="step-title"><span className="step-no">1</span>选车型</h2>
        <form onSubmit={handleSearch} className="starter-search">
          <input
            ref={inputRef}
            value={query}
            onChange={(e) => changeQuery(e.target.value)}
            placeholder="品牌、车系、型号都行，例如：问界、M9、坦克300"
            aria-label="搜索车型"
            autoFocus
          />
          <button type="submit" disabled={search.isFetching}>
            {search.isFetching ? "搜索中…" : "搜索"}
          </button>
        </form>
        {!result && !search.error && (
          <p className="meta">输入品牌、车系或型号的一部分就行，拼音也可以；停一下就出结果。可以选几款车一起研究。</p>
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
          <div className={`vehicle-results${search.isPlaceholderData ? " stale" : ""}`}>
            <table className="result-table vehicle-table">
              <thead>
                <tr><th /><th>车系</th><th>品牌</th><th>状态</th><th>口碑数</th></tr>
              </thead>
              <tbody>
                {result.items.map((c) => {
                  const checked = selected.some((s) => s.seriesid === c.seriesid);
                  const times = studied.get(c.seriesid) ?? 0;
                  return (
                    <tr key={c.seriesid} onClick={() => toggle(c)} className={checked ? "highlight-row" : ""}>
                      {/* 点勾选框时别再冒泡到整行，否则选了又被行的点击取消 */}
                      <td><input type="checkbox" checked={checked} onChange={() => toggle(c)} onClick={(e) => e.stopPropagation()} aria-label={`选择 ${c.seriesname}`} /></td>
                      <td>
                        {c.seriesname}
                        {times > 0 && (
                          <button
                            type="button"
                            className="tag tag-blue vehicle-studied"
                            title="在下面的研究库里只看这款车"
                            onClick={(e) => {
                              e.stopPropagation();
                              onShowCar(c.seriesid, c.seriesname);
                            }}
                          >
                            研究过 {times} 次 ›
                          </button>
                        )}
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
          </div>
        )}
        {result && result.total > result.items.length && (
          <p className="meta">还有 {result.total - result.items.length} 款没列出，输入更完整的名字缩小范围。</p>
        )}
      </div>

      <form className="starter-confirm" onSubmit={handleSubmit}>
        <h2 className="step-title"><span className="step-no">2</span>确认并提交</h2>
        <div className="confirm-row">
          <span className="confirm-label">已选</span>
          <div className="picked-row" aria-label="已选车型">
            {selected.length === 0 && <span className="meta">还没选，在左边的结果里勾选</span>}
            {selected.map((c) => (
              <button key={c.seriesid} type="button" className="chip on" onClick={() => toggle(c)} aria-label={`取消选择 ${c.seriesname}`}>
                {c.seriesname} <X size={12} aria-hidden="true" />
              </button>
            ))}
          </div>
        </div>
        <div className="confirm-row">
          <label className="confirm-label" htmlFor="review-years">口碑范围</label>
          <div>
            <select id="review-years" value={years} onChange={(e) => setYears(Number(e.target.value))}>
              <option value={0}>全部</option>
              {RANGE_OPTIONS.map((n) => (
                <option key={n} value={n}>近 {n} 年</option>
              ))}
            </select>
            <p className="meta">{years ? `只用 ${sinceText(years)} 以后发表的口碑。` : "用这款车的全部口碑。"}</p>
          </div>
        </div>
        <div className="confirm-row">
          <span className="confirm-label">小红书</span>
          <div>
            <label className="check">
              <input type="checkbox" checked={useXhs && xhsReady} disabled={!xhsReady} onChange={(e) => setUseXhs(e.target.checked)} />
              同时抓小红书笔记
            </label>
            {xhs && !xhsReady && (
              <p className="meta">小红书账号{xhs.state_label}，暂时不能勾选，请联系管理员绑定。</p>
            )}
            {xhs && xhsReady && (
              <p className="meta">今天还剩 {xhs.remaining} 篇笔记额度；已抓过的笔记不重抓、不占额度。</p>
            )}
            {useXhs && xhsReady && selected.map((s) => {
              const name = xhsNames[s.seriesid] ?? defaultSearchName(s);
              const base = name.trim() || defaultSearchName(s);
              return (
                <div key={s.seriesid} className="xhs-name">
                  <span className="meta">{s.seriesname} 搜索用的车型名</span>
                  <input
                    value={name} maxLength={40}
                    onChange={(e) => setXhsNames((prev) => ({ ...prev, [s.seriesid]: e.target.value }))}
                    aria-label={`${s.seriesname} 小红书搜索用的车型名`}
                  />
                  <p className="meta">将搜 {xhs.scene_words.length + 1} 个词：{[base, ...xhs.scene_words.map((w) => `${base} ${w}`)].join("、")}</p>
                </div>
              );
            })}
          </div>
        </div>
        <div className="confirm-row">
          <label className="confirm-label" htmlFor="purpose">研究用途</label>
          <input id="purpose" value={purpose} onChange={(e) => setPurpose(e.target.value)} maxLength={80}
            placeholder="选填，例如：比亚迪 12 月商务场景输入" />
        </div>
        <div className="confirm-row">
          <label className="confirm-label" htmlFor="initiator">发起人</label>
          <input id="initiator" value={initiator} onChange={(e) => setInitiator(e.target.value)} maxLength={20}
            placeholder="选填，这台浏览器会记住" />
        </div>
        {recent.map(({ car, study }) => (
          <p key={car.seriesid} className="meta studied-note">
            ⓘ {car.seriesname} {relativeTime(study.created_at)} 研究过（{study.review_years ? `近 ${study.review_years} 年` : "全部口碑"}
            {study.sources.includes("xiaohongshu") ? " · 含小红书" : " · 仅汽车之家"}）
            <Link to={studyHome(study)}>看结果 ›</Link>
          </p>
        ))}
        <div className="confirm-submit">
          <button type="submit" disabled={submitting || selected.length === 0}>
            {submitting ? "提交中…" : "开始研究"}
          </button>
          {selected.length === 0 && <span className="meta">先在左边选车型</span>}
          {submitError && <span className="fail">{submitError}</span>}
        </div>
        <p className="step-three">
          <span className="step-no">3</span>
          大约半小时到一小时出结果（看口碑多少），可以先离开，做完后在下面的研究库里看。
        </p>
      </form>
    </section>
  );
}
