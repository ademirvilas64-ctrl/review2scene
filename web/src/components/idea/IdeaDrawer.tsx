import { useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, ChevronDown, ChevronLeft, ChevronRight, ExternalLink, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { errorText } from "../../api/client";
import {
  IDEA_EVIDENCE_PAGE, prefetchEvidence, setIdeaDirection, useCard, useEvidence, useReview, useStudyMarks,
} from "../../api/queries";
import type { CardDetail, EvidenceItem, Mark } from "../../api/types";
import { isTyping } from "../../lib/keys";
import { operatorName } from "../../lib/operator";
import { sourcesText } from "../../lib/platforms";
import type { DetailState, EvidenceView } from "../../lib/urlState";
import RelationBadge from "../card/RelationBadge";
import Fold from "../detail/Fold";
import Highlighter, { type HlSpan } from "../evidence/Highlighter";
import MarkButton from "../marks/MarkButton";
import { useMarkActions } from "../marks/MarkProvider";

const spansOf = (marks: Mark[]): HlSpan[] => marks.map((m) => ({ ...m, kind: "support" as const }));

/** 一条口碑一个满宽横条（v4.17）：加粗平台和车型；正文是有高亮的那一段，「看整篇口碑」原地展开。 */
function ReviewBlock({
  item,
  cardNo,
  flash,
  onNavigate,
}: {
  item: EvidenceItem;
  cardNo: string;
  flash: boolean;
  onNavigate: (no: string) => void;
}) {
  const [whole, setWhole] = useState(false);
  const { data: full, isLoading } = useReview(whole ? item.review_id : null, cardNo);
  const sections = useMemo(() => {
    if (whole && full) {
      return full.sections.map((s) => ({
        seq: s.seq, name: s.name, score: s.score, text: s.text,
        marks: full.hits.filter((h) => h.section === s.seq),
      }));
    }
    return item.sections ?? [];
  }, [whole, full, item.sections]);
  const xhs = item.platform_key === "xiaohongshu";
  return (
    <article className={`idea-ev${flash ? " flash" : ""}`} id={`ev-review-${item.review_id}`}>
      <header className="idea-ev-head">
        {item.main && <span className="voice-kind support">主线</span>}
        <b>{item.platform} · {xhs && item.title ? `《${item.title}》` : item.vehicle}</b>
        <span className="meta">{[xhs ? item.vehicle : item.spec, item.date].filter(Boolean).join(" · ")}</span>
        <span className="spacer" />
        <a href={item.url} target="_blank" rel="noopener noreferrer" className="meta idea-ev-link">
          原文 <ExternalLink size={11} aria-hidden="true" />
        </a>
      </header>
      {sections.map((s) => (
        <p className="idea-ev-text" key={s.seq}>
          {s.name && <span className="idea-ev-sec">{s.name}{s.score != null ? ` · ${s.score} 分` : ""}</span>}
          <Highlighter text={s.text} spans={spansOf(s.marks)} />
        </p>
      ))}
      <footer className="idea-ev-foot">
        <button type="button" className="chain-link" aria-expanded={whole} onClick={() => setWhole(!whole)}>
          {whole ? "收起整篇 ▴" : "看整篇口碑 ▾"}
        </button>
        {whole && isLoading && <span className="meta">加载中…</span>}
        {(item.also?.length ?? 0) > 0 && (
          <span className="meta idea-ev-also">
            这条口碑还支撑：
            {item.also!.map((a) => (
              <button key={a.no} type="button" className="chain-link" onClick={() => onNavigate(a.no)} title={a.title}>
                {a.short} {a.title}
              </button>
            ))}
          </span>
        )}
      </footer>
    </article>
  );
}

/** 口碑原文（或也支持这一点的评价）：一条接一条往下排，一次 10 条；车主原声那一组带筛选（按环节、按车型）。 */
function ReviewList({
  card,
  view,
  detail,
  onDetail,
  onNavigate,
  target,
}: {
  card: CardDetail;
  view: EvidenceView;
  detail?: DetailState;
  onDetail?: (patch: Partial<DetailState>) => void;
  onNavigate: (no: string) => void;
  /** 要滚到的那条口碑（草稿里点了原话、旧链接带的 review）；n 每次点都变，同一条也会再滚一次 */
  target?: { review: number; n: number } | null;
}) {
  const filters = Boolean(detail && onDetail);
  const query = useEvidence(
    card.no, { view, node: filters ? detail!.node : null, veh: filters ? detail!.veh : null }, IDEA_EVIDENCE_PAGE,
  );
  const items = query.data?.pages.flatMap((p) => p.items) ?? [];
  const first = query.data?.pages[0];
  const { hasNextPage, isFetchingNextPage, fetchNextPage } = query;
  const [flash, setFlash] = useState<number | null>(null);

  // 滚到要看的那条：还没加载到就接着往下取（最多取到底）
  const loadedIds = items.map((it) => it.review_id).join(",");
  useEffect(() => {
    if (!target) return;
    const el = document.getElementById(`ev-review-${target.review}`);
    if (el) {
      el.scrollIntoView({ block: "start", behavior: "smooth" });
      setFlash(target.review);
      const timer = window.setTimeout(() => setFlash(null), 1600);
      return () => window.clearTimeout(timer);
    }
    if (hasNextPage && !isFetchingNextPage) void fetchNextPage();
  }, [target, loadedIds, hasNextPage, isFetchingNextPage, fetchNextPage]);

  if (query.isLoading) return <p className="hint">加载中…</p>;
  if (query.error) return <div className="error-box">{errorText(query.error)}</div>;
  const total = first?.total ?? 0;
  const nodes = first?.facets.nodes.filter((n) => n.key !== "eval") ?? [];
  const vehicles = first?.facets.vehicles ?? [];
  return (
    <div className="idea-evs">
      {filters && (nodes.length > 1 || vehicles.length > 1) && (
        <div className="idea-ev-filters">
          {nodes.length > 1 && (
            <span className="chip-row" role="group" aria-label="只看">
              <span className="chip-label">只看</span>
              <button className={`chip${detail!.node ? "" : " on"}`} onClick={() => onDetail!({ node: null })}>全部</button>
              {nodes.map((n) => (
                <button key={n.key} className={`chip${detail!.node === n.key ? " on" : ""}`}
                  onClick={() => onDetail!({ node: detail!.node === n.key ? null : n.key })}>
                  {n.label} {n.reviews}
                </button>
              ))}
            </span>
          )}
          {vehicles.length > 1 && (
            <span className="chip-row" role="group" aria-label="车型">
              <span className="chip-label">车型</span>
              <button className={`chip${detail!.veh === null ? " on" : ""}`} onClick={() => onDetail!({ veh: null })}>全部</button>
              {vehicles.map((v) => (
                <button key={v.series_id} className={`chip${detail!.veh === v.series_id ? " on" : ""}`}
                  onClick={() => onDetail!({ veh: detail!.veh === v.series_id ? null : v.series_id })}>
                  {v.name} {v.reviews}
                </button>
              ))}
            </span>
          )}
        </div>
      )}
      {items.length === 0 && <p className="hint">没有符合条件的口碑。</p>}
      {items.map((it) => (
        <ReviewBlock key={it.review_id} item={it} cardNo={card.no} flash={flash === it.review_id} onNavigate={onNavigate} />
      ))}
      {hasNextPage && (
        <button type="button" className="secondary idea-ev-more" disabled={isFetchingNextPage} onClick={() => void fetchNextPage()}>
          {isFetchingNextPage ? "加载中…" : `再看 ${Math.min(IDEA_EVIDENCE_PAGE, total - items.length)} 条（还有 ${total - items.length} 条）`}
        </button>
      )}
    </div>
  );
}

/**
 * Idea 详情抽屉（PLAN §7.11 v4.16；v4.17 改成一页）：从右侧滑出，左边列表不动。
 * 顶上是上一条 / 下一条（按列表当前的顺序，键盘 ↑↓ 也行）、第几条、书签、关闭（× 或 Esc）。
 * 往下一路是：标题和标签 → 草稿 7 栏 → 口碑原文（一条口碑一个横条）→ 也支持这一点的评价（收起）→ 解决方案。
 * sequence：列表当前的顺序（编号）；不在里面的（比如被筛掉了）用详情接口给的上一条、下一条。
 */
export default function IdeaDrawer({
  cardNo,
  sequence,
  detail,
  onDetail,
  onNavigate,
  onClose,
}: {
  cardNo: string;
  sequence: string[];
  detail: DetailState;
  onDetail: (patch: Partial<DetailState>) => void;
  onNavigate: (no: string) => void;
  onClose: () => void;
}) {
  const { data: card, isLoading, error } = useCard(cardNo);
  const studyId = card?.study.id ?? 0;
  const { data: marks } = useStudyMarks(studyId ? [studyId] : []);
  const queryClient = useQueryClient();
  const actions = useMarkActions();
  const [issuesOpen, setIssuesOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const bodyRef = useRef<HTMLDivElement>(null);
  const [target, setTarget] = useState<{ review: number; n: number } | null>(null);

  useEffect(() => {
    void prefetchEvidence(queryClient, cardNo, IDEA_EVIDENCE_PAGE);
  }, [queryClient, cardNo]);

  const index = sequence.indexOf(cardNo);
  const prev = index > 0 ? sequence[index - 1] : index < 0 ? card?.prev?.no ?? null : null;
  const next = index >= 0 ? sequence[index + 1] ?? null : card?.next?.no ?? null;

  useEffect(() => {
    bodyRef.current?.scrollTo(0, 0);
    setIssuesOpen(false);
  }, [cardNo]);

  // 链接里带了口碑（旧的 tab=evidence&review=…、入库候选的「原文」）：滚到那条；只带 tab=evidence 的滚到口碑原文开头
  const wantReview = detail.view !== "evaluation" ? detail.review : null;
  const wantList = detail.tab === "evidence";
  const loaded = Boolean(card);
  useEffect(() => {
    if (!loaded) return;
    if (wantReview !== null) setTarget((t) => ({ review: wantReview, n: (t?.n ?? 0) + 1 }));
    else if (wantList) requestAnimationFrame(() => document.getElementById("idea-reviews")?.scrollIntoView({ block: "start" }));
  }, [cardNo, loaded, wantReview, wantList]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (isTyping(e)) return;
      if (e.key === "Escape") onClose();
      else if (e.key === "ArrowDown" && next) {
        e.preventDefault();
        onNavigate(next);
      } else if (e.key === "ArrowUp" && prev) {
        e.preventDefault();
        onNavigate(prev);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [prev, next, onNavigate, onClose]);

  async function changeDirection(direction: string) {
    if (!card?.idea || saving || direction === card.idea.direction) return;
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

  function jumpTo(review: number | null) {
    if (review === null) return;
    // 筛选可能把它筛掉了：先清掉筛选
    if (detail.node || detail.veh !== null) onDetail({ node: null, veh: null });
    setTarget((t) => ({ review, n: (t?.n ?? 0) + 1 }));
  }

  const idea = card?.idea;
  const mark = card ? marks?.marks.find((m) => m.card_id === card.id) : undefined;

  return (
    <aside className="idea-drawer" role="dialog" aria-modal="false" aria-label="idea 详情">
      <div className="drawer-bar">
        <button type="button" className="nav-card" disabled={!prev} onClick={() => prev && onNavigate(prev)} title="上一条（↑）">
          <ChevronLeft size={14} aria-hidden="true" />上一条
        </button>
        <button type="button" className="nav-card" disabled={!next} onClick={() => next && onNavigate(next)} title="下一条（↓）">
          下一条<ChevronRight size={14} aria-hidden="true" />
        </button>
        {index >= 0 && <span className="meta">{index + 1} / {sequence.length}</span>}
        <span className="spacer" />
        {card && <MarkButton cardId={card.id} mark={mark} showLabel />}
        <button type="button" className="drawer-close" onClick={onClose} aria-label="关闭（Esc）" title="关闭（Esc）">
          <X size={18} />
        </button>
      </div>
      <div className="drawer-scroll" ref={bodyRef}>
        {isLoading && <p className="hint">加载中…</p>}
        {error && <div className="error-box">{errorText(error)}</div>}
        {card && !idea && <div className="error-box">这一条不是座舱 idea</div>}
        {card && idea && (
          <>
            <header className="drawer-head">
              <h2>{card.story.title}</h2>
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
                <span>{card.no} · 与场景库：<RelationBadge relation={card.relation} refs={card.relation_refs} /></span>
                {card.relation !== "新卡" && card.relation_refs.length > 0 && (
                  <span>（{card.relation_refs.map((r) => `#${r.id} ${r.title}`).join("；")}）</span>
                )}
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

            <section className="draft-table" aria-label="草稿">
              <h3>草稿</h3>
              {idea.draft.map((row) => (
                <div className={`draft-row${row.text ? "" : " empty"}`} key={row.key}>
                  <span className="draft-label">{row.label}</span>
                  <span className="draft-text">
                    {!row.text ? (
                      <span className="meta">原声里没说到</span>
                    ) : row.source === "原话" ? (
                      <button type="button" className="chain-link" title="看这句在原文里"
                        onClick={() => jumpTo(row.review_id ?? idea.main_review_id)}>
                        「{row.text}」
                      </button>
                    ) : (
                      row.text
                    )}
                  </span>
                  <span className={`draft-source ${row.source === "原话" ? "quote" : "derived"}`}>{row.text ? row.source : ""}</span>
                </div>
              ))}
              <p className="meta">原话是主线车主的逐字片段，点了看它在原文里的位置；推导的几栏由平台根据原话续写，没有原话支撑的具体事实不写。</p>
            </section>

            <section className="idea-reviews" id="idea-reviews" aria-label="口碑原文">
              <h3>口碑原文 · {card.review_count} 条</h3>
              <ReviewList card={card} view="support" detail={detail} onDetail={onDetail} onNavigate={onNavigate} target={target} />
              {idea.also_scenes.length > 0 && (
                <p className="meta">也出现在：{idea.also_scenes.map((a) => `${a.scene} ${a.owners} 位`).join("；")}</p>
              )}
            </section>

            {idea.eval_count > 0 && (
              <Fold id="idea-evaluation" title="也支持这一点的评价" summary={`${idea.eval_count} 条，只是评价，不算进车主数`}>
                <ReviewList card={card} view="evaluation" onNavigate={onNavigate} />
              </Fold>
            )}

            {idea.solutions.length > 0 && (
              <section className="idea-solutions-block" aria-label="解决方案">
                <h3>解决方案 <span className="meta">AI 起草，仅供参考</span></h3>
                <ol className="idea-solutions">
                  {idea.solutions.map((s) => <li key={s}>{s}</li>)}
                </ol>
              </section>
            )}
          </>
        )}
      </div>
    </aside>
  );
}
