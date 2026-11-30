import { useQuery } from "@tanstack/react-query";
import { Search, X } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { Link, useParams, useSearchParams } from "react-router";
import { api } from "../../api/client";
import { useFiltered } from "../../api/queries";
import type { StageNotes } from "../../api/types";
import StudyTabs from "../../components/StudyTabs";
import { parseTerms, splitByTerms } from "../../lib/terms";
import { XhsNoteList, XhsProgressBlock, type XhsProgress } from "./XhsStudyPanel";

type Progress = {
  id: number;
  short_id: string;
  status: string;
  created_at: string;
  initiator: string | null;
  series: string[];
  review_range: string;
  review_since: string | null;
  reviews_listed: number;
  reviews_fetched: number;
  reviews_extracted: number;
  card_count: number;
  error_summary: string | null;
  notes: StageNotes;
  tasks: Record<string, Record<string, number>>;
  failures: { task: string; error: string }[];
  sources: string[];
  xhs: XhsProgress | null;
  /** 出什么（v4.15）：ideas 座舱 idea | cards 场景卡 */
  pipeline?: "cards" | "ideas";
};

type Experience = {
  extraction_id: number;
  show_id: string;
  spec_name: string | null;
  syear: number | null;
  post_time: string | null;
  platform: string;
  url: string;
  polarity: string;
  touchpoint: string;
  share_signal?: string;
  context?: { who?: string[]; where?: string; stage_hint?: string };
  nodes?: { role: string; text: string; quote: string }[];
};

const STATUS_LABEL: Record<string, string> = { pending: "待开始", running: "进行中", done: "已完成", failed: "出错" };
const POLARITY_OPTIONS = ["全部", "好评", "值得分享", "不满", "不及预期"];
const LIMIT = 50;
const STAGE_CLASS: Record<string, string> = { 等待: "wait", 进行中: "run", 完成: "done", 失败: "fail" };

const STAGES: { label: string; types: string[]; xhs?: boolean; only?: "cards" | "ideas" }[] = [
  { label: "抓取口碑", types: ["fetch_list", "fetch_detail"] },
  { label: "小红书笔记", types: ["xhs_search", "xhs_detail", "xhs_screen"], xhs: true },
  { label: "抽取体验", types: ["extract"] },
  { label: "主题与用车场景", types: ["theme_cell"] },
  { label: "范围与分级", types: ["voices"], only: "ideas" },
  { label: "要点归并", types: ["points"] },
  { label: "写卡", types: ["write_card"], only: "cards" },
  { label: "写草稿和 idea", types: ["write_idea"], only: "ideas" },
  { label: "与场景库比对", types: ["relate"] },
];

/** 被挡在外面的原声（v4.15）：只留一行数字和原因分布，点开能看原话，专门用来抽查有没有误杀。 */
function FilteredBlock({ studyId, notes }: { studyId: number; notes: NonNullable<StageNotes["voices"]> }) {
  const [open, setOpen] = useState(false);
  const { data, isLoading } = useFiltered(studyId, open);
  if (!notes.out) return null;
  const reasons = Object.entries(notes.out_reasons).sort((a, b) => b[1] - a[1]);
  return (
    <div className="filtered-block">
      <button type="button" className="chain-link" aria-expanded={open} onClick={() => setOpen(!open)}>
        已过滤 {notes.out} 条（不属于座舱里的事）{open ? " ▴" : " ▸"}
      </button>
      <span className="meta"> {reasons.map(([r, n]) => `${r} ${n}`).join(" · ")}</span>
      {open && isLoading && <p className="hint">加载中…</p>}
      {open && data && (
        <div className="filtered-list">
          {data.reasons.map((g) => (
            <details key={g.reason}>
              <summary>{g.reason} · {g.count} 条{g.count > g.items.length ? `（列出最近 ${g.items.length} 条）` : ""}</summary>
              <ul>
                {g.items.map((it) => (
                  <li key={it.experience_id}>
                    「{it.quote}」
                    <span className="meta"> {[it.vehicle, it.date, it.platform].filter(Boolean).join(" · ")} </span>
                    <a href={it.url} target="_blank" rel="noopener noreferrer" className="meta">原文↗</a>
                  </li>
                ))}
              </ul>
            </details>
          ))}
        </div>
      )}
    </div>
  );
}

function stageOf(tasks: Progress["tasks"], types: string[]) {
  let total = 0;
  let done = 0;
  let failed = 0;
  for (const t of types) {
    for (const [status, n] of Object.entries(tasks[t] ?? {})) {
      total += n;
      if (status === "done") done += n;
      if (status === "failed") failed += n;
    }
  }
  const active = total - done - failed;
  const label = total === 0 ? "等待" : active > 0 ? "进行中" : failed && !done ? "失败" : "完成";
  return { total, done, failed, label };
}

function Marked({ text, terms }: { text: string; terms: string[] }) {
  if (!terms.length) return <>{text}</>;
  return (
    <>
      {splitByTerms(text, terms).map((p, i) => (p.hit ? <mark key={i}>{p.text}</mark> : <span key={i}>{p.text}</span>))}
    </>
  );
}

function ExperienceList({ studyId }: { studyId: number }) {
  // 类型、关键词、页码都写进链接，刷新或发给同事都能保留（PLAN §10.3）
  const [sp, setSp] = useSearchParams();
  const polarity = POLARITY_OPTIONS.includes(sp.get("type") ?? "") ? sp.get("type")! : "全部";
  const q = sp.get("q") ?? "";
  const theme = sp.get("theme") ?? "";
  const point = sp.get("point") ?? "";
  const offset = Math.max(0, Number(sp.get("offset")) || 0);
  const terms = parseTerms(q);
  const [draft, setDraft] = useState(q);
  useEffect(() => setDraft(q), [q]);

  function update(patch: { type?: string; q?: string; offset?: number; theme?: string }) {
    const next = new URLSearchParams(sp);
    const set = (k: string, v: string | undefined) => (v ? next.set(k, v) : next.delete(k));
    if ("type" in patch) set("type", patch.type === "全部" ? undefined : patch.type);
    if ("q" in patch) set("q", patch.q?.trim() || undefined);
    if ("theme" in patch) {
      set("theme", patch.theme || undefined);
      next.delete("point");
    }
    set("offset", patch.offset ? String(patch.offset) : undefined);
    setSp(next, { replace: true });
  }

  function handleSearch(e: FormEvent) {
    e.preventDefault();
    update({ q: draft });
  }

  const { data, isLoading, isFetching } = useQuery({
    queryKey: ["experiences", studyId, polarity, terms.join(" "), theme, point, offset],
    queryFn: () => {
      const params = new URLSearchParams({ limit: String(LIMIT), offset: String(offset) });
      if (polarity !== "全部") params.set("polarity", polarity);
      if (terms.length) params.set("q", terms.join(" "));
      if (theme) params.set("theme", theme);
      if (theme && point) params.set("point", point);
      return api<{ total: number; items: Experience[] }>(`/api/studies/${studyId}/experiences?${params}`);
    },
    placeholderData: (prev) => prev,
  });
  const total = data?.total ?? 0;
  const filtered = terms.length > 0 || polarity !== "全部" || !!theme;
  return (
    <section className="section" id="experiences">
      <div className="section-head">
        <h2>体验列表 {data && (total > 0 || filtered) && <span className="hint">（共 {total} 条）</span>}</h2>
        <div className="chip-row">
          {POLARITY_OPTIONS.map((opt) => (
            <button key={opt} className={`chip${polarity === opt ? " on" : ""}`} onClick={() => update({ type: opt })}>
              {opt}
            </button>
          ))}
        </div>
      </div>
      <form className="row exp-search" onSubmit={handleSearch} role="search">
        <label htmlFor="exp-q" className="visually-hidden">搜索体验</label>
        <input
          id="exp-q"
          type="search"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          placeholder="搜索触点、概括和原文，多个词用空格隔开，如：换电 排队"
          maxLength={200}
        />
        <button type="submit"><Search size={14} aria-hidden="true" /> 搜索</button>
        {q && (
          <button type="button" className="secondary" onClick={() => update({ q: "" })}>清除</button>
        )}
        {isFetching && !isLoading && <span className="meta">搜索中…</span>}
      </form>
      {theme && (
        <div className="chip-row exp-filter">
          <span className="chip-label">只看</span>
          <button className="chip on" onClick={() => update({ theme: "" })} aria-label="取消只看这个主题">
            主题「{theme}」{point ? ` · 要点「${point}」` : ""} <X size={12} aria-hidden="true" />
          </button>
          <Link to={`/studies/${studyId}/themes`} className="meta">回主题总览</Link>
        </div>
      )}
      {isLoading && <p className="hint">加载中…</p>}
      {data && data.items.length === 0 && (
        <p className="hint">{filtered ? "没有符合条件的体验。" : "暂无数据，采集和抽取完成后会出现在这里。"}</p>
      )}
      <div className="exp-list">
        {data?.items.map((exp, i) => (
          <div key={`${exp.extraction_id}-${i}`} className="exp-item">
            <div className="row">
              <span className={`polarity ${exp.polarity === "不满" || exp.polarity === "不及预期" ? "neg" : "pos"}`}>
                <span className="polarity-dot" aria-hidden="true" />{exp.polarity}
              </span>
              <strong><Marked text={exp.touchpoint} terms={terms} /></strong>
              {exp.share_signal && exp.share_signal !== "无" && <span className="tag">{exp.share_signal}</span>}
              <span className="spacer" />
              <span className="meta">
                {exp.platform} · {exp.spec_name || "款型不详"} · {exp.post_time ?? ""}{" "}
                <a href={exp.url} target="_blank" rel="noopener noreferrer">原文↗</a>
              </span>
            </div>
            <ol className="exp-nodes">
              {exp.nodes?.map((n, j) => (
                <li key={j}>
                  <span className="tag">{n.role}</span> <Marked text={n.text} terms={terms} />
                  {n.quote && <q className="meta"> <Marked text={n.quote} terms={terms} /></q>}
                </li>
              ))}
            </ol>
          </div>
        ))}
      </div>
      {total > LIMIT && (
        <div className="row pager">
          <button className="secondary" onClick={() => update({ offset: Math.max(0, offset - LIMIT) })} disabled={offset === 0}>上一页</button>
          <span className="hint">{offset + 1}–{Math.min(offset + LIMIT, total)} / {total}</span>
          <button className="secondary" onClick={() => update({ offset: offset + LIMIT })} disabled={offset + LIMIT >= total}>下一页</button>
        </div>
      )}
    </section>
  );
}

export default function StudyDetailPage() {
  const studyId = Number(useParams().id);
  const { data: p, error } = useQuery({
    queryKey: ["progress", studyId],
    queryFn: () => api<Progress>(`/api/studies/${studyId}/progress`),
    refetchInterval: (q) => (q.state.data && ["done", "failed"].includes(q.state.data.status) ? false : 3000),
  });

  return (
    <main className="page">
      {error && <div className="error-box">{(error as Error).message}</div>}
      {p && (
        <>
          <div className="section-head">
            <div>
              <h1>{p.short_id}</h1>
              <p className="lead">
                {p.series.join("、")} · {p.review_range} · {STATUS_LABEL[p.status] ?? p.status}
                {p.initiator ? ` · 发起人 ${p.initiator}` : ""} · {new Date(p.created_at).toLocaleString("zh-CN")}
              </p>
            </div>
            {p.status === "done" && (
              p.pipeline === "ideas"
                ? <Link to={`/studies/${studyId}/ideas`} className="button">看 Idea →</Link>
                : <Link to={`/studies/${studyId}/themes`} className="button">看主题总览 →</Link>
            )}
          </div>
          <StudyTabs studyId={studyId} cardCount={p.card_count} ideas={p.pipeline === "ideas"} />
          {p.error_summary && <div className="error-box">{p.error_summary}</div>}

          <section className="section">
            <h2>进度</h2>
            <p className="hint">
              {p.review_since
                ? `列表已翻到 ${p.reviews_listed} 条口碑，其中时间范围内 ${p.reviews_fetched} 条 · 已抽取 ${p.reviews_extracted} 条`
                : `已抓取口碑 ${p.reviews_fetched} 条 · 已抽取 ${p.reviews_extracted} 条`}
              {p.status === "running" ? " · 每 3 秒刷新" : ""}
            </p>
            <ol className="stages">
              {STAGES.filter((s) => (!s.xhs || p.xhs) && (!s.only || s.only === (p.pipeline ?? "cards"))).map((s, i, shown) => {
                const st = stageOf(p.tasks, s.types);
                // 没有自己的任务、后面的阶段却已经开始：结果沿用了之前抽好的（同一条口碑不重复抽取），算完成
                if (st.total === 0 && shown.slice(i + 1).some((later) => stageOf(p.tasks, later.types).total > 0)) {
                  st.label = "完成";
                }
                return (
                  <li key={s.label} className={`stage stage-${STAGE_CLASS[st.label]}`}>
                    <span className="stage-name">{s.label}</span>
                    <span className="stage-state">{st.label}</span>
                    {st.total > 1 && (
                      <span className="meta">
                        {st.done}/{st.total}{st.failed ? ` · 失败 ${st.failed}` : ""}
                      </span>
                    )}
                  </li>
                );
              })}
            </ol>
            {p.notes.theme_cell && (
              <p className="meta">
                抽到 {p.notes.theme_cell.experiences} 条体验、{p.notes.theme_cell.themes} 个主题；
                {p.notes.theme_cell.specific !== undefined
                  ? `${p.notes.theme_cell.specific} 条归到具体用车场景（其中 ${p.notes.theme_cell.by_purpose ?? 0} 条参考了购车用途），` +
                    `${p.notes.theme_cell.general ?? 0} 条属于补能、停车等特殊情形，${p.notes.theme_cell.no_scene} 条没说明场景（归通用，照样参与出卡）。`
                  : `${p.notes.theme_cell.with_scene} 条说明了场景，${p.notes.theme_cell.no_scene} 条没说明（照样参与出卡）。`}
              </p>
            )}
            {(p.notes.theme_cell?.basis_rejected ?? 0) > 0 && (
              <p className="meta">
                {p.notes.theme_cell?.basis_rejected} 条体验模型归了具体场景，但依据在原文里找不到，按没说明场景处理。
              </p>
            )}
            {p.notes.voices && (
              <p className="meta">
                范围与分级：{p.notes.voices.experiences} 条体验里，故事级 {p.notes.voices.story} 条、线索级 {p.notes.voices.clue} 条、
                评价级 {p.notes.voices.eval} 条（汇成话题小结）
                {p.notes.voices.skipped ? `，${p.notes.voices.skipped} 条因模型输出不合规没判定` : ""}。
              </p>
            )}
            {p.notes.voices && <FilteredBlock studyId={studyId} notes={p.notes.voices} />}
            {p.notes.points && p.pipeline !== "ideas" && (
              <p className="meta">
                {p.notes.points.aspects} 种说法按意思归并成 {p.notes.points.points} 个要点；
                出卡门槛 {p.notes.points.threshold} 位车主（同一要点、同一方向，范围内共 {p.notes.points.owners} 位车主）。
              </p>
            )}
            {p.notes.write_idea && (
              <p className="meta">
                故事级、线索级的原声按需求合成 {p.notes.write_idea.needs} 个需求，写出 {p.notes.write_idea.written} 条 idea
                （有故事 {p.notes.write_idea.story}、只有线索 {p.notes.write_idea.clue}）；话题小结 {p.notes.write_idea.topics} 个。
                {p.notes.write_idea.failed ? ` ${p.notes.write_idea.failed} 条因模型出错没写成。` : ""}
              </p>
            )}
            {p.notes.write_idea?.warning && <p className="warn-line">{p.notes.write_idea.warning}</p>}
            {(p.notes.points?.point_fallback ?? 0) > 0 && (
              <p className="meta">{p.notes.points?.point_fallback} 条体验的说法没能归并（模型输出不合规），按原说法作要点。</p>
            )}
            {p.notes.write_card?.threshold !== undefined && (
              <p className="meta">
                {p.notes.write_card.scene_threshold !== undefined
                  ? `场景卡 ${p.notes.write_card.scene_cards ?? 0} 张达到门槛（至少 ${p.notes.write_card.scene_threshold} 位车主），` +
                    `通用卡 ${p.notes.write_card.points} 个要点达到门槛；出卡 ${p.notes.write_card.written} 张，` +
                    `其中场景卡 ${p.notes.write_card.scene_written ?? 0} 张、通用卡 ${p.notes.write_card.general ?? 0} 张。`
                  : `${p.notes.write_card.points} 个要点达到门槛，出卡 ${p.notes.write_card.written} 张，` +
                    (p.notes.write_card.general !== undefined
                      ? `其中通用卡 ${p.notes.write_card.general} 张（${p.notes.write_card.no_scene ?? 0} 张车主大多没说明场景）。`
                      : `其中场景未说明 ${p.notes.write_card.no_scene ?? 0} 张。`)}
              </p>
            )}
            {p.notes.write_card?.warning && <p className="warn-line">{p.notes.write_card.warning}</p>}
            {(p.notes.theme_cell?.scene_skipped ?? 0) > 0 && (
              <p className="warn-line">
                另有 {p.notes.theme_cell?.scene_skipped} 条体验因模型输出不合规，没能判定用车场景（不是口碑里看不出场景）。
              </p>
            )}
            {(p.notes.theme_cell?.theme_fallback ?? 0) > 0 && (
              <p className="meta">{p.notes.theme_cell?.theme_fallback} 条体验的主题没能归并，按车主原话的触点作主题。</p>
            )}
            {p.notes.write_card?.shortfall && <p className="warn-line">{p.notes.write_card.shortfall}</p>}
            {(p.notes.write_card?.failed ?? 0) > 0 && (
              <p className="warn-line">{p.notes.write_card?.failed} 张卡因模型出错没写成。</p>
            )}
            {p.failures.length > 0 && (
              <details className="failures">
                <summary>最近失败的任务 {p.failures.length} 个</summary>
                <ul>
                  {p.failures.map((f, i) => (
                    <li key={i}>
                      {f.task}：<span className="meta">{f.error}</span>
                    </li>
                  ))}
                </ul>
              </details>
            )}
          </section>

          {p.xhs && <XhsProgressBlock xhs={p.xhs} running={p.status === "running" || p.status === "pending"} />}
          {p.xhs && <XhsNoteList studyId={studyId} running={p.status === "running" || p.status === "pending"} />}

          <ExperienceList studyId={studyId} />
        </>
      )}
    </main>
  );
}
