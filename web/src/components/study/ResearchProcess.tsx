import { useEffect, useRef, useState } from "react";
import { useLocation } from "react-router";
import { useFiltered, useStudyProgress } from "../../api/queries";
import type { StageNotes, StudyProgress } from "../../api/types";
import { XhsNoteList, XhsProgressBlock, type XhsProgress } from "../../routes/studies/XhsStudyPanel";

const STAGE_CLASS: Record<string, string> = { 等待: "wait", 进行中: "run", 完成: "done", 失败: "fail" };

type Step = { label: string; types: string[]; xhs?: boolean; only?: "cards" | "ideas" };

const STAGES: Step[] = [
  { label: "抓取口碑", types: ["fetch_list", "fetch_detail"] },
  { label: "小红书笔记", types: ["xhs_search", "xhs_detail", "xhs_screen"], xhs: true },
  { label: "抽取体验", types: ["extract"] },
  { label: "主题与用车场景", types: ["theme_cell"] },
  { label: "范围与分级", types: ["voices"], only: "ideas" },
  { label: "要点归并", types: ["points"] },
  { label: "写卡", types: ["write_card"], only: "cards" },
  { label: "写草稿和 idea", types: ["write_idea"], only: "ideas" },
  { label: "与场景库比对", types: ["relate"] },
  { label: "写研究概述", types: ["overview"], only: "ideas" },
];

const n = (v: number | undefined) => (v ?? 0).toLocaleString("zh-CN");

/** 每一步产出了什么（v4.17）：做完的步写结果，没做完的写进度。 */
function outputOf(step: Step, p: StudyProgress): string[] {
  const t = p.notes;
  switch (step.label) {
    case "抓取口碑":
      return [`汽车之家 ${n(p.reviews_fetched)} 篇`];
    case "小红书笔记":
      return p.xhs ? [`留下 ${n(p.xhs.kept)} 篇`] : [];
    case "抽取体验":
      return t.theme_cell ? [`${n(t.theme_cell.experiences)} 条体验`] : [`已抽 ${n(p.reviews_extracted)} 篇`];
    case "主题与用车场景":
      return t.theme_cell ? [`${n(t.theme_cell.themes)} 个主题`, `${n(t.theme_cell.with_scene)} 条交代了场景`] : [];
    case "范围与分级":
      return t.voices
        ? [`去掉 ${n(t.voices.out)} 条座舱以外的事`, `留下故事 ${n(t.voices.story)} · 线索 ${n(t.voices.clue)} · 评价 ${n(t.voices.eval)}`]
        : [];
    case "要点归并":
      return t.points ? [`${n(t.points.aspects)} 种说法`, `归成 ${n(t.points.points)} 个要点`] : [];
    case "写卡":
      return t.write_card ? [`${n(t.write_card.written)} 张场景卡`] : [];
    case "写草稿和 idea":
      return t.write_idea
        ? [`${n(t.write_idea.voices)} 条原声`, `合成 ${n(t.write_idea.written)} 条 idea`, `话题小结 ${n(t.write_idea.topics)} 个`]
        : [];
    case "与场景库比对":
      return t.relate ? Object.entries(t.relate.counts).map(([k, v]) => `${k} ${n(v)}`) : [];
    case "写研究概述":
      return t.overview ? [t.overview.text ? "写好了，在 Idea 页最上面" : "没写成"] : [];
    default:
      return [];
  }
}

/** 被挡在外面的原声（v4.15）：只留一行数字和原因分布，点开能看原话，专门用来抽查有没有误杀。 */
function FilteredBlock({ studyId, notes }: { studyId: number; notes: NonNullable<StageNotes["voices"]> }) {
  // 带 #filtered 的链接（v4.16 的研究过程页、页头里点过来的）：直接展开、滚过来
  const { hash } = useLocation();
  const [open, setOpen] = useState(hash === "#filtered");
  const ref = useRef<HTMLDivElement>(null);
  const { data, isLoading } = useFiltered(studyId, open);
  const loaded = Boolean(data);
  useEffect(() => {
    if (hash !== "#filtered") return;
    setOpen(true);
    if (loaded) ref.current?.scrollIntoView({ block: "start", behavior: "smooth" });
  }, [hash, loaded]);
  if (!notes.out) return null;
  const reasons = Object.entries(notes.out_reasons).sort((a, b) => b[1] - a[1]);
  return (
    <div className="filtered-block" id="filtered" ref={ref}>
      <button type="button" className="chain-link" aria-expanded={open} onClick={() => setOpen(!open)}>
        去掉的 {notes.out.toLocaleString("zh-CN")} 条座舱以外的事，按原因看原话 {open ? "▴" : "▸"}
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

function stageOf(tasks: StudyProgress["tasks"], types: string[]) {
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

/**
 * 研究过程（PLAN §7.11 v4.17，原「研究过程」页签）：放在主题总览最上面。一条横向的步骤，做完的步写产出、没做完的写进度；
 * 下面是提醒、去掉的原话、各步的详细数字、出错的任务、小红书的搜索词和笔记清单（默认收起）。
 */
export default function ResearchProcess({ studyId }: { studyId: number }) {
  const { data: p } = useStudyProgress(studyId);
  const running = p?.status === "running" || p?.status === "pending";
  if (!p) return null;
  const ideas = p.pipeline === "ideas";
  const steps = STAGES.filter((s) => (!s.xhs || p.xhs) && (!s.only || s.only === (p.pipeline ?? "cards")));

  return (
    <>
      {p.error_summary && <div className="error-box">{p.error_summary}</div>}
      <section className="process-section" aria-label="研究过程">
        <h2>
          研究过程{" "}
          <span className="hint">
            {running
              ? `正在研究，每 3 秒刷新 · ${p.review_since ? `列表已翻到 ${n(p.reviews_listed)} 篇，时间范围内 ${n(p.reviews_fetched)} 篇` : `已抓 ${n(p.reviews_fetched)} 篇`}，已抽取 ${n(p.reviews_extracted)} 篇`
              : `这 ${n(p.card_count)} ${ideas ? "条 idea" : "张场景卡"}是这样一步步做出来的`}
          </span>
        </h2>
        <ol className="steps">
          {steps.map((s, i) => {
            const st = stageOf(p.tasks, s.types);
            // 没有自己的任务、后面的阶段却已经开始：结果沿用了之前抽好的（同一条口碑不重复抽取），算完成
            if (st.total === 0 && steps.slice(i + 1).some((later) => stageOf(p.tasks, later.types).total > 0)) {
              st.label = "完成";
            }
            // 研究概述可以事后补写（不经过任务队列）：有概述就算这一步做完了
            if (s.types[0] === "overview" && p.notes.overview && st.label === "等待") st.label = "完成";
            const out = st.label === "完成" ? outputOf(s, p) : [];
            return (
              <li key={s.label} className={`step stage-${STAGE_CLASS[st.label]}`}>
                <span className="step-head"><span className="step-num">{i + 1}</span>{s.label}</span>
                {out.length > 0 ? (
                  out.map((line) => <span key={line} className="step-out">{line}</span>)
                ) : (
                  <span className="stage-state">
                    {st.label}
                    {st.total > 1 && st.label !== "等待" && (
                      <span className="meta"> {st.done}/{st.total}{st.failed ? ` · 失败 ${st.failed}` : ""}</span>
                    )}
                  </span>
                )}
              </li>
            );
          })}
        </ol>

            {p.notes.voices && <FilteredBlock studyId={studyId} notes={p.notes.voices} />}
            {p.notes.write_idea?.warning && <p className="warn-line">{p.notes.write_idea.warning}</p>}
            {p.notes.write_card?.warning && <p className="warn-line">{p.notes.write_card.warning}</p>}
            {(p.notes.theme_cell?.scene_skipped ?? 0) > 0 && (
              <p className="warn-line">
                另有 {p.notes.theme_cell?.scene_skipped} 条体验因模型输出不合规，没能判定用车场景（不是口碑里看不出场景）。
              </p>
            )}
            {p.notes.write_card?.shortfall && <p className="warn-line">{p.notes.write_card.shortfall}</p>}
            {(p.notes.write_card?.failed ?? 0) > 0 && (
              <p className="warn-line">{p.notes.write_card?.failed} 张卡因模型出错没写成。</p>
            )}
            {(p.notes.write_idea?.failed ?? 0) > 0 && (
              <p className="warn-line">{p.notes.write_idea?.failed} 条 idea 因模型出错没写成。</p>
            )}
            {p.notes.theme_cell && (
              <details className="process-details">
                <summary>各步的详细数字</summary>
                <p className="meta">
                  抽到 {p.notes.theme_cell.experiences} 条体验、{p.notes.theme_cell.themes} 个主题；
                  {p.notes.theme_cell.specific !== undefined
                    ? `${p.notes.theme_cell.specific} 条归到具体用车场景（其中 ${p.notes.theme_cell.by_purpose ?? 0} 条参考了购车用途），` +
                      `${p.notes.theme_cell.general ?? 0} 条属于补能、停车等特殊情形，${p.notes.theme_cell.no_scene} 条没说明场景（归通用）。`
                    : `${p.notes.theme_cell.with_scene} 条说明了场景，${p.notes.theme_cell.no_scene} 条没说明（照样参与出卡）。`}
                </p>
                {(p.notes.theme_cell.basis_rejected ?? 0) > 0 && (
                  <p className="meta">
                    {p.notes.theme_cell.basis_rejected} 条体验模型归了具体场景，但依据在原文里找不到，按没说明场景处理。
                  </p>
                )}
                {(p.notes.theme_cell.theme_fallback ?? 0) > 0 && (
                  <p className="meta">{p.notes.theme_cell.theme_fallback} 条体验的主题没能归并，按车主原话的触点作主题。</p>
                )}
                {p.notes.voices && (
                  <p className="meta">
                    范围与分级：{p.notes.voices.experiences} 条体验里，故事级 {p.notes.voices.story} 条、线索级 {p.notes.voices.clue} 条、
                    评价级 {p.notes.voices.eval} 条（汇成话题小结）
                    {p.notes.voices.skipped ? `，${p.notes.voices.skipped} 条因模型输出不合规没判定` : ""}。
                  </p>
                )}
                {p.notes.points && p.pipeline !== "ideas" && (
                  <p className="meta">
                    {p.notes.points.aspects} 种说法按意思归并成 {p.notes.points.points} 个要点；
                    出卡门槛 {p.notes.points.threshold} 位车主（同一要点、同一方向，范围内共 {p.notes.points.owners} 位车主）。
                  </p>
                )}
                {(p.notes.points?.point_fallback ?? 0) > 0 && (
                  <p className="meta">{p.notes.points?.point_fallback} 条体验的说法没能归并（模型输出不合规），按原说法作要点。</p>
                )}
                {p.notes.write_idea && (
                  <p className="meta">
                    故事级、线索级的原声按需求合成 {p.notes.write_idea.needs} 个需求，写出 {p.notes.write_idea.written} 条 idea
                    （有故事 {p.notes.write_idea.story}、只有线索 {p.notes.write_idea.clue}）；话题小结 {p.notes.write_idea.topics} 个。
                  </p>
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
              </details>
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
            {p.notes.overview?.failed && p.notes.overview.text === null && (
              <p className="meta">研究概述没写成：{p.notes.overview.failed}</p>
            )}
            {p.xhs && (
              <details className="process-details">
                <summary>小红书的搜索词和笔记清单</summary>
                <XhsProgressBlock xhs={p.xhs as unknown as XhsProgress} running={running} />
                <XhsNoteList studyId={studyId} running={running} />
              </details>
            )}
          </section>
    </>
  );
}
