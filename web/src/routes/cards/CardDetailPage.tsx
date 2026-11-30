import { AlertTriangle, ChevronDown, ChevronLeft, ChevronRight, X } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Link, useLocation, useNavigate, useParams, useSearchParams } from "react-router";
import { usePrefetchEvidence, useCard, useStudyMarks } from "../../api/queries";
import type { CardDetail } from "../../api/types";
import CardFields from "../../components/detail/CardFields";
import BreakdownChain from "../../components/detail/BreakdownChain";
import SourceBars from "../../components/detail/SourceBars";
import SummaryBar from "../../components/detail/SummaryBar";
import PolarityBadge from "../../components/card/PolarityBadge";
import RelationBadge from "../../components/card/RelationBadge";
import EvidencePanel from "../../components/evidence/EvidencePanel";
import MarkButton from "../../components/marks/MarkButton";
import { GENERAL_SCENE } from "../../lib/grouping";
import { isTyping } from "../../lib/keys";
import { rememberLastCard } from "../../lib/scrollMemory";
import { sourcesText } from "../../lib/platforms";
import { DEFAULT_DETAIL, detailSearch, parseDetail, type DetailState } from "../../lib/urlState";
import IdeaDetail from "./IdeaDetail";

/**
 * 场景依据 / 场景说明（PLAN §7.3 v4.10）：归到具体场景的卡列出依据（原文句子点一下跳到原文高亮处，或购车用途）；
 * 通用卡写明几位车主没说明场景、几位属于特殊情形、另有哪些零散场景。v4.10 前"场景未说明"的卡只有后两项。
 */
function SceneBlock({ card, onPick }: { card: CardDetail; onPick: (review: number) => void }) {
  const note = card.scene_note;
  const basis = note.basis ?? [];
  const scattered = note.scattered ?? [];
  const general = card.scene === GENERAL_SCENE;
  // v4.10 前按场景单元出的卡没有场景说明，不显示这一块
  if (!basis.length && !scattered.length && !(general && note.no_scene !== undefined)) return null;
  return (
    <div className="side-block" id="scene-basis">
      <span className="cf-label">{general ? "场景说明" : "场景依据"}</span>
      {general && note.no_scene !== undefined && (
        <p className="side-text">
          {note.no_scene} 位车主没说明场景{note.general ? `，${note.general} 位属于补能、停车等特殊情形` : ""}。
        </p>
      )}
      {!general && note.stated !== undefined && <p className="side-text">{note.stated} 位车主说明了这个场景：</p>}
      {basis.length > 0 && (
        <ul className="basis-list">
          {basis.map((b, i) => (
            <li key={i}>
              {b.kind === "text" && b.review !== null ? (
                <button type="button" className="chain-link" title="看原文" onClick={() => onPick(b.review as number)}>
                  {b.label}
                </button>
              ) : (
                <span>{b.label}</span>
              )}
              {b.owners > 1 && <span className="meta"> · {b.owners} 位</span>}
            </li>
          ))}
        </ul>
      )}
      {scattered.length > 0 && (
        <p className="side-text meta">
          另有车主提到了场景，但比较分散、不够单独成卡：
          {scattered.slice(0, 5).map((x) => `${x.scene} ${x.owners} 位`).join("；")}
          {scattered.length > 5 && ` 等 ${scattered.length} 个场景`}。
        </p>
      )}
    </div>
  );
}

/**
 * 场景卡详情（PLAN §7.4）：标题下是概要条（用车场景、角色 / 位置、需求类别、证据，v4.14），「看全部原文」一键切到口碑原文；
 * 左栏拆招链、来源分布、反向声音、与场景库关系；右侧"场景卡 / 口碑原文"两个页签。
 * 卡片、页签、节点、车型、口碑都写进链接，可以直接发给同事。
 * v4.12：标题旁是标记为入库候选的书签；从入库候选页、合并查看页点进来的，「返回」回到那一页。
 */
export default function CardDetailPage() {
  const params = useParams();
  const studyId = Number(params.id);
  const cardNo = params.cardNo ?? "";
  const [sp, setSp] = useSearchParams();
  const state = parseDetail(sp);
  const navigate = useNavigate();
  const { data: card, isLoading, error } = useCard(cardNo);
  usePrefetchEvidence(cardNo);
  const [hoverKeys, setHoverKeys] = useState<string[]>([]);
  const [issuesOpen, setIssuesOpen] = useState(false);
  const { data: marks } = useStudyMarks([studyId]);
  const location = useLocation();
  // 从哪个列表点进来的（入库候选、合并查看、带筛选的场景卡列表）；直接打开链接时回这个研究的场景卡列表
  // （座舱 idea 回 Idea 页，v4.15）
  const back = (location.state as { from?: string } | null)?.from;
  const linkState = back ? { from: back } : undefined;
  const isIdeaPath = location.pathname.includes("/ideas/");
  const listUrl = back ?? `/studies/${studyId}/${isIdeaPath || card?.kind === "idea" ? "ideas" : "cards"}`;
  // 返回列表时回到原来的位置；翻过上一张 / 下一张的，停在最后看的这张（v4.14）
  const backState = { restoreScroll: true };
  useEffect(() => {
    if (cardNo) rememberLastCard(listUrl, cardNo);
  }, [listUrl, cardNo]);

  const search = sp.toString();
  const setState = useCallback(
    (patch: Partial<DetailState>, replace = false) => {
      const next = { ...parseDetail(new URLSearchParams(search)), ...patch };
      setSp(new URLSearchParams(detailSearch(next)), { replace, state: location.state });
    },
    [search, setSp, location.state],
  );

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !isTyping(e)) navigate(listUrl, { state: backState });
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [navigate, listUrl]);

  if (isLoading) return <main className="page"><p className="hint">加载场景卡…</p></main>;
  if (error || !card) {
    return (
      <main className="page">
        <div className="error-box">{error ? (error as Error).message : "场景卡不存在"}</div>
        <p><Link to={listUrl} state={backState}>← 回到场景卡列表</Link></p>
      </main>
    );
  }

  if (card.kind === "idea" && card.idea) {
    return (
      <IdeaDetail
        key={card.no}
        card={card}
        studyId={studyId}
        state={state}
        setState={setState}
        mark={marks?.marks.find((m) => m.card_id === card.id)}
        listUrl={listUrl}
        backState={backState}
        linkState={linkState}
      />
    );
  }

  const openEvidence = (patch: Partial<DetailState> = {}) =>
    setState({ tab: "evidence", view: "support", node: null, veh: null, review: null, ...patch });
  const cardLink = (no: string) => `/studies/${studyId}/cards/${encodeURIComponent(no)}`;
  const showBasis = () => {
    const el = document.getElementById("scene-basis");
    el?.scrollIntoView({ block: "center", behavior: "smooth" });
    el?.classList.remove("flash");
    void el?.offsetWidth;
    el?.classList.add("flash");
  };

  return (
    <main className={`detail dir-${card.direction === "正向" ? "pos" : "neg"}`}>
      <header className="detail-head">
        <div className="detail-title-row">
          <Link to={listUrl} state={backState} className="back"><ChevronLeft size={16} aria-hidden="true" />返回</Link>
          <PolarityBadge polarity={card.polarity} direction={card.direction} />
          <h1>{card.story.title}</h1>
          <MarkButton cardId={card.id} mark={marks?.marks.find((m) => m.card_id === card.id)} showLabel />
          <span className="spacer" />
          {card.prev && (
            <Link to={cardLink(card.prev.no)} state={linkState} className="nav-card" title={card.prev.title}>
              <ChevronLeft size={14} aria-hidden="true" />{card.prev.short}
            </Link>
          )}
          {card.next && (
            <Link to={cardLink(card.next.no)} state={linkState} className="nav-card" title={card.next.title}>
              {card.next.short}<ChevronRight size={14} aria-hidden="true" />
            </Link>
          )}
          <Link to={listUrl} state={backState} className="close" aria-label="关闭"><X size={18} /></Link>
        </div>
        <SummaryBar
          card={card}
          onBasis={showBasis}
          onEvidence={() => openEvidence()}
          onCounter={() => openEvidence({ view: "counter" })}
          onVehicle={(sid) => openEvidence({ veh: sid })}
        />
        <p className="meta detail-meta">
          <span>
            {card.no} · 主题「{card.theme}」{card.point && ` · 要点「${card.point}」`}
            {sourcesText(card.sources) && ` · ${sourcesText(card.sources)}`} · 与场景库：
            <RelationBadge relation={card.relation} refs={card.relation_refs} />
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
            <ul>
              {card.issues.map((i) => (
                <li key={i}>{i}</li>
              ))}
            </ul>
          </div>
        )}
      </header>

      <div className="detail-body">
        <aside className="detail-left">
          <BreakdownChain
            nodes={card.nodes}
            missing={card.missing_roles}
            hoverKeys={hoverKeys}
            active={state.tab === "evidence" ? state.node : null}
            onPick={(key) => openEvidence({ node: key })}
          />
          <SourceBars vehicles={card.vehicles} active={state.veh} onPick={(sid) => openEvidence({ veh: sid })} />
          <div className="side-block">
            {card.counter_count > 0 ? (
              <button type="button" className="chain-link" onClick={() => openEvidence({ view: "counter" })}>
                反向声音 {card.counter_count} 条 ›
              </button>
            ) : (
              <span className="meta">反向声音 0 条</span>
            )}
          </div>
          <div className="side-block">
            <span className="cf-label">与场景库</span>
            {card.relation === "新卡" ? (
              <span>新卡（场景库里没有同类卡片）</span>
            ) : (
              <ul className="rel-list">
                {card.relation_refs.map((r) => (
                  <li key={r.id}>
                    {card.relation === "补证据" ? "补证据" : "相关"} #{r.id} {r.title}
                  </li>
                ))}
              </ul>
            )}
          </div>
          <SceneBlock card={card} onPick={(review) => openEvidence({ node: "ctx", review })} />
          {card.kind === "scene" && (
            <div className="side-block">
              <span className="cf-label">包含的要点</span>
              <ul className="rel-list">
                {card.scene_points.map((p) => (
                  <li key={p.point}>{p.point} · {p.owners} 位</li>
                ))}
              </ul>
              {card.versions.length > 0 && <p className="side-text meta">同一主题在其他场景的卡：</p>}
              {card.versions.length > 0 && (
                <ul className="rel-list">
                  {card.versions.map((v) => (
                    <li key={v.no}>
                      <Link to={cardLink(v.no)} state={linkState}>{v.short}</Link> {v.scene} · {v.owners} 位
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}
          {card.point && (
            <div className="side-block">
              <span className="cf-label">同一要点</span>
              <p className="side-text">
                「{card.point}」{card.direction === "正向" ? "正向" : "负向"}共 {card.point_owners} 位车主，本卡 {card.owner_count} 位。
              </p>
              {card.versions.length > 0 && (
                <p className="side-text meta">{card.kind === "general" ? "这个要点还出现在这些场景卡里：" : "这个要点在其他场景的卡："}</p>
              )}
              {card.versions.length > 0 && (
                <ul className="rel-list">
                  {card.versions.map((v) => (
                    <li key={v.no}>
                      <Link to={cardLink(v.no)} state={linkState}>{v.short}</Link> {v.scene} · {v.owners} 位
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}
          {card.scene !== GENERAL_SCENE && card.no_scene_count > 0 && (
            <p className="meta side-block">
              {card.point ? `同一要点另有 ${card.no_scene_count} 条口碑没有说明场景。` : `另有 ${card.no_scene_count} 条口碑提到「${card.theme}」，但没有说明场景。`}
            </p>
          )}
        </aside>

        <section className="detail-right">
          <div className="tabs" role="tablist">
            <button
              role="tab"
              aria-selected={state.tab === "card"}
              className={state.tab === "card" ? "on" : ""}
              onClick={() => setState({ ...DEFAULT_DETAIL })}
            >
              场景卡
            </button>
            <button
              role="tab"
              aria-selected={state.tab === "evidence"}
              className={state.tab === "evidence" ? "on" : ""}
              onClick={() => setState({ ...DEFAULT_DETAIL, tab: "evidence" })}
            >
              口碑原文 {card.review_count}
            </button>
          </div>
          {state.tab === "card" ? (
            <CardFields
              card={card}
              onHover={setHoverKeys}
              onPickNode={(key) => openEvidence({ node: key })}
              onOpenVoice={(view, review) => openEvidence({ view, review })}
              onAllEvidence={() => openEvidence()}
            />
          ) : (
            <EvidencePanel card={card} studyId={studyId} state={state} setState={setState} />
          )}
        </section>
      </div>
    </main>
  );
}
