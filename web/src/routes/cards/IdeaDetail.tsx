import { useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, ChevronDown, ChevronLeft, ChevronRight, X } from "lucide-react";
import { useMemo, useState } from "react";
import { Link } from "react-router";
import { errorText } from "../../api/client";
import { setIdeaDirection } from "../../api/queries";
import type { CardDetail, CardMark, Voice } from "../../api/types";
import Fold from "../../components/detail/Fold";
import EvidencePanel from "../../components/evidence/EvidencePanel";
import Highlighter, { type HlSpan } from "../../components/evidence/Highlighter";
import RelationBadge from "../../components/card/RelationBadge";
import MarkButton from "../../components/marks/MarkButton";
import { useMarkActions } from "../../components/marks/MarkProvider";
import { ideaPath } from "../../lib/ideas";
import { operatorName } from "../../lib/operator";
import { sourcesText } from "../../lib/platforms";
import { DEFAULT_DETAIL, type DetailState } from "../../lib/urlState";

/** 车主原声先显示主线 + 4 位，再看一次多 10 位：几十位车主时页面不至于太长 */
const VOICE_FIRST = 5;
const VOICE_STEP = 10;

function IdeaVoice({ voice, label, onOpen }: { voice: Voice; label?: string; onOpen: () => void }) {
  const spans: HlSpan[] = useMemo(() => voice.marks.map((m) => ({ ...m, kind: "support" as const })), [voice]);
  const where = [
    voice.title ? `《${voice.title}》` : "",
    [voice.vehicle, voice.spec].filter(Boolean).join(" "),
    voice.date ?? "",
    voice.platform,
  ].filter(Boolean);
  return (
    <div className="voice voice-support">
      {label && <span className="voice-kind support">{label}</span>}
      <div className="voice-body">
        <p className="voice-text">
          「{voice.lead && "…"}
          <Highlighter text={voice.text} spans={spans} />
          {voice.tail && "…"}」
        </p>
        <p className="meta voice-meta">
          {where.join(" · ")}
          <button type="button" className="chain-link voice-open" onClick={onOpen}>看原文 ›</button>
        </p>
      </div>
    </div>
  );
}

/**
 * 草稿页（PLAN §7.11 v4.15）：点进一条座舱 idea 打开。从上到下：标题、用车场景、3.0 方向（可改）、书签；
 * 用户需求和解决方案（另外的解法展开看）；草稿 7 栏（每栏标原话或推导，原话点了到原文高亮处）；和场景库的关系；
 * 车主原声（主线车主在前，时刻、卡在哪、怎么变通三处高亮）；也支持这一点的评价（默认收起）。
 * 另一个页签是口碑原文，沿用场景卡的阅读器。
 */
export default function IdeaDetail({
  card,
  studyId,
  state,
  setState,
  mark,
  listUrl,
  backState,
  linkState,
}: {
  card: CardDetail;
  studyId: number;
  state: DetailState;
  setState: (patch: Partial<DetailState>, replace?: boolean) => void;
  mark: CardMark | undefined;
  listUrl: string;
  backState: object;
  linkState: object | undefined;
}) {
  const idea = card.idea!;
  const queryClient = useQueryClient();
  const actions = useMarkActions();
  const [issuesOpen, setIssuesOpen] = useState(false);
  const [moreSolutions, setMoreSolutions] = useState(false);
  const [saving, setSaving] = useState(false);
  const [shown, setShown] = useState(VOICE_FIRST);
  const open = (patch: Partial<DetailState>) =>
    setState({ tab: "evidence", view: "support", node: null, veh: null, review: null, ...patch });
  const support = card.voices.support;
  const evaluation = card.voices.evaluation ?? [];

  async function changeDirection(direction: string) {
    if (saving || direction === idea.direction) return;
    setSaving(true);
    try {
      await setIdeaDirection(card.no, direction, operatorName());
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["card", card.no] }),
        queryClient.invalidateQueries({ queryKey: ["study-cards", studyId] }),
        queryClient.invalidateQueries({ queryKey: ["merged-cards"] }),
      ]);
      actions.notify(`已把 3.0 方向改成「${direction}」`);
    } catch (e) {
      actions.notify(errorText(e), "error");
    } finally {
      setSaving(false);
    }
  }

  return (
    <main className="detail idea-detail">
      <header className="detail-head">
        <div className="detail-title-row">
          <Link to={listUrl} state={backState} className="back"><ChevronLeft size={16} aria-hidden="true" />返回 Idea</Link>
          <h1>{card.story.title}</h1>
          <MarkButton cardId={card.id} mark={mark} showLabel />
          <span className="spacer" />
          {card.prev && (
            <Link to={ideaPath(studyId, card.prev.no)} state={linkState} className="nav-card" title={card.prev.title}>
              <ChevronLeft size={14} aria-hidden="true" />上一条
            </Link>
          )}
          {card.next && (
            <Link to={ideaPath(studyId, card.next.no)} state={linkState} className="nav-card" title={card.next.title}>
              下一条<ChevronRight size={14} aria-hidden="true" />
            </Link>
          )}
          <Link to={listUrl} state={backState} className="close" aria-label="关闭"><X size={18} /></Link>
        </div>
        <p className="idea-detail-meta">
          <span className="tag">{card.scene}</span>
          <label className="direction-pick">
            <span className="meta">3.0 方向</span>
            <select value={idea.direction} onChange={(e) => void changeDirection(e.target.value)} disabled={saving}>
              {idea.directions.map((d) => <option key={d} value={d}>{d}</option>)}
            </select>
            {idea.direction_changed && <span className="meta">（有人改过）</span>}
          </label>
          <span className={`idea-evidence ${idea.evidence}`}>{idea.evidence === "story" ? "有故事" : "只有线索"}</span>
          <span>{card.owner_count} 位车主{card.owner_count === 1 ? " · 孤例" : ""}</span>
          <span className="meta">{card.vehicles.map((v) => v.name).join("、")}</span>
          {sourcesText(card.sources) && <span className="meta">{sourcesText(card.sources)}</span>}
        </p>
        <p className="meta detail-meta">
          <span>
            {card.no} · 与场景库：<RelationBadge relation={card.relation} refs={card.relation_refs} />
          </span>
          <span className="spacer" />
          {card.issues.length > 0 && (
            <button type="button" className="chain-link issues-toggle" aria-expanded={issuesOpen} onClick={() => setIssuesOpen(!issuesOpen)}>
              <AlertTriangle size={13} aria-hidden="true" /> 校验有 {card.issues.length} 项未通过
              <ChevronDown size={13} aria-hidden="true" className={issuesOpen ? "flip" : ""} />
            </button>
          )}
        </p>
        {issuesOpen && (
          <div className="warn-box detail-issues">
            <ul>{card.issues.map((i) => <li key={i}>{i}</li>)}</ul>
          </div>
        )}
      </header>

      <div className="tabs" role="tablist">
        <button role="tab" aria-selected={state.tab === "card"} className={state.tab === "card" ? "on" : ""}
          onClick={() => setState({ ...DEFAULT_DETAIL })}>
          草稿
        </button>
        <button role="tab" aria-selected={state.tab === "evidence"} className={state.tab === "evidence" ? "on" : ""}
          onClick={() => setState({ ...DEFAULT_DETAIL, tab: "evidence" })}>
          口碑原文 {card.review_count}
        </button>
      </div>

      {state.tab === "evidence" ? (
        <EvidencePanel card={card} studyId={studyId} state={state} setState={setState} />
      ) : (
        <div className="idea-body">
          <section className="idea-pair">
            <div>
              <h3>用户需求</h3>
              <p>{idea.need}</p>
            </div>
            <div>
              <h3>解决方案</h3>
              <p>{idea.solutions[0] ?? ""}</p>
              {idea.solutions.length > 1 && (
                <>
                  <button type="button" className="chain-link" aria-expanded={moreSolutions} onClick={() => setMoreSolutions(!moreSolutions)}>
                    {moreSolutions ? "收起" : `另外 ${idea.solutions.length - 1} 个解法`} {moreSolutions ? "▴" : "▸"}
                  </button>
                  {moreSolutions && (
                    <ol className="idea-solutions" start={2}>
                      {idea.solutions.slice(1).map((s) => <li key={s}>{s}</li>)}
                    </ol>
                  )}
                </>
              )}
            </div>
          </section>

          <section className="draft-table" aria-label="草稿">
            <h3>草稿</h3>
            {idea.draft.map((row) => (
              <div className={`draft-row${row.text ? "" : " empty"}`} key={row.key}>
                <span className="draft-label">{row.label}</span>
                <span className="draft-text">
                  {!row.text ? (
                    <span className="meta">原声里没说到</span>
                  ) : row.source === "原话" ? (
                    <button type="button" className="chain-link" title="看原文"
                      onClick={() => open({ review: row.review_id ?? idea.main_review_id })}>
                      「{row.text}」
                    </button>
                  ) : (
                    row.text
                  )}
                </span>
                <span className={`draft-source ${row.source === "原话" ? "quote" : "derived"}`}>{row.text ? row.source : ""}</span>
              </div>
            ))}
            <p className="meta">原话是主线车主的逐字片段；推导的几栏由平台根据原话续写，没有原话支撑的具体事实不写。</p>
          </section>

          <section className="side-block idea-relation">
            <span className="cf-label">和场景库</span>
            {card.relation === "新卡" ? (
              <span>新卡（场景库里没有同类卡片）</span>
            ) : (
              <ul className="rel-list">
                {card.relation_refs.map((r) => (
                  <li key={r.id}>{card.relation === "补证据" ? "补证据" : "相关"} #{r.id} {r.title}</li>
                ))}
              </ul>
            )}
          </section>

          <section className="voices" aria-label="车主原声">
            <h3>车主原声 · {card.owner_count} 位</h3>
            {support.slice(0, shown).map((v, i) => (
              <IdeaVoice key={v.review_id} voice={v} label={i === 0 ? "主线" : undefined}
                onOpen={() => open({ view: "support", review: v.review_id })} />
            ))}
            {support.length > shown && (
              <button type="button" className="chain-link voice-more" onClick={() => setShown(shown + VOICE_STEP)}>
                再看 {Math.min(VOICE_STEP, support.length - shown)} 条（还有 {support.length - shown} 条）
              </button>
            )}
            {idea.also_scenes.length > 0 && (
              <p className="meta">也出现在：{idea.also_scenes.map((a) => `${a.scene} ${a.owners} 位`).join("；")}</p>
            )}
          </section>

          {evaluation.length > 0 && (
            <Fold id="idea-evaluation" title="也支持这一点的评价" summary={`${idea.eval_count} 条，只是评价，不算进车主数`}>
              {evaluation.map((v) => (
                <IdeaVoice key={v.review_id} voice={v} onOpen={() => open({ view: "evaluation", review: v.review_id })} />
              ))}
            </Fold>
          )}
        </div>
      )}
    </main>
  );
}
