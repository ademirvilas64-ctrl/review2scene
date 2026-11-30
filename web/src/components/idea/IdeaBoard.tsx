import { ChevronDown, ChevronRight, Search, SlidersHorizontal, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from "react";
import { useLocation, useSearchParams } from "react-router";
import type { CardFace, CardMark, MergedStudy, StageNotes, StudyMarks, TopicSummary } from "../../api/types";
import { useCollapsed, useSessionValue } from "../../lib/collapse";
import { AGENT_DIRECTIONS, groupIdeas, ideaDirection, ideaListSearch, matchesIdea, parseIdeaList, type IdeaListState } from "../../lib/ideas";
import { hasXhs, matchesPlatform, PLATFORM_FILTERS } from "../../lib/platforms";
import { useScrollMemory } from "../../lib/scrollMemory";
import { sourceLine } from "../card/CardBoard";
import { useMarkActions } from "../marks/MarkProvider";
import IdeaRow from "./IdeaRow";
import TopicSummaries from "./TopicSummaries";

/** 合并查看时一组先画多少条（同 PLAN §7.10）：多了不卡 */
const BATCH = 60;

/**
 * Idea 页的主体（PLAN §7.11 v4.15）：筛选条、勾选条、按 10 个用车场景分组的座舱 idea 长条、页底话题小结。
 * 分组点组名展开、收起，不跳页；单个研究默认全部展开，合并查看默认全部收起、一组先画 60 条。
 * 单个研究的 Idea 页和多研究合并查看共用。
 */
export default function IdeaBoard({
  items,
  sceneOrder,
  vehicles,
  topics,
  notes,
  scope,
  merged,
  selecting,
  marks,
  renderExport,
}: {
  items: CardFace[];
  sceneOrder: string[];
  vehicles: { series_id: number; name: string; cards: number }[];
  topics: TopicSummary[];
  notes?: StageNotes;
  /** 收起状态记在谁名下：单个研究是研究 id，合并查看是那一组研究 */
  scope: number | string;
  merged?: MergedStudy[];
  selecting: boolean;
  marks: StudyMarks | undefined;
  renderExport: (cardIds: number[], nickname: boolean, evidence: number) => ReactNode;
}) {
  const [sp, setSp] = useSearchParams();
  const location = useLocation();
  const actions = useMarkActions();
  const state = useMemo(() => parseIdeaList(sp), [sp]);
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const [nickname, setNickname] = useState(false);
  const [moreOpen, setMoreOpen] = useState(false);
  const [draft, setDraft] = useState(state.q);
  useEffect(() => setDraft(state.q), [state.q]);
  const [limits, setLimits] = useSessionValue<Record<string, number>>(`r2s:idea-limits:${scope}`, {});
  const toolbarRef = useRef<HTMLDivElement>(null);
  useScrollMemory(true, true);

  const update = (patch: Partial<IdeaListState>) => {
    setSp(new URLSearchParams(ideaListSearch({ ...state, ...patch })), { replace: true });
    const el = toolbarRef.current;
    if (el) {
      const top = Math.max(0, el.getBoundingClientRect().top + window.scrollY - 12);
      if (window.scrollY > top) window.scrollTo({ top });
    }
  };

  const marked = useMemo(() => new Map<number, CardMark>((marks?.marks ?? []).map((m) => [m.card_id, m])), [marks]);
  const sources = useMemo(() => new Map((merged ?? []).map((s) => [s.id, sourceLine(s)])), [merged]);
  const visible = useMemo(() => items.filter((c) => matchesIdea(c, state, marked)), [items, state, marked]);
  const groups = useMemo(() => groupIdeas(visible, sceneOrder), [visible, sceneOrder]);
  const store = useCollapsed(scope, "idea-scene");
  const keys = groups.map((g) => g.scene);
  // 合并查看默认全部收起：记下来的是「展开了哪几组」
  const isClosed = (key: string) => (merged ? !store.collapsed.has(key) : store.collapsed.has(key));
  const closeAll = () => (merged ? store.expandAll() : store.collapseAll(keys));
  const openAll = () => (merged ? store.collapseAll(keys) : store.expandAll());
  const limitOf = (key: string) => (merged ? limits[key] ?? BATCH : Infinity);

  const directionCounts = useMemo(() => {
    const counts = new Map<string, number>();
    for (const c of items) counts.set(ideaDirection(c), (counts.get(ideaDirection(c)) ?? 0) + 1);
    return counts;
  }, [items]);
  const vehName = new Map(vehicles.map((v) => [v.series_id, v.name]));
  const studyName = new Map((merged ?? []).map((m) => [m.id, m.short_id]));
  const hidden = [
    ...state.study.map((id) => ({ key: `st${id}`, label: `研究：${studyName.get(id) ?? id}`,
      clear: () => update({ study: state.study.filter((x) => x !== id) }) })),
    ...state.veh.map((id) => ({ key: `veh${id}`, label: `来源车型：${vehName.get(id) ?? id}`,
      clear: () => update({ veh: state.veh.filter((x) => x !== id) }) })),
    ...(state.plat
      ? [{ key: "plat", label: `平台：${PLATFORM_FILTERS.find((p) => p.id === state.plat)?.label ?? state.plat}`,
          clear: () => update({ plat: null }) }]
      : []),
  ];

  const from = location.pathname + location.search;
  const markedIdeas = items.filter((c) => marked.has(c.id));
  const pickedIds = [...picked];
  const pickedEvidence = items.filter((c) => picked.has(c.id) && c.relation === "补证据").length;
  const pickedUnmarked = pickedIds.filter((id) => !marked.has(id));
  const toggle = (id: number) => setPicked((prev) => {
    const next = new Set(prev);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    return next;
  });

  function search(e: FormEvent) {
    e.preventDefault();
    update({ q: draft });
  }

  const write = notes?.write_idea;
  const voices = notes?.voices;

  return (
    <>
      {(write || voices) && (
        <p className="meta idea-summary">
          {voices && `${voices.experiences} 条体验里，${voices.story} 条讲了故事、${voices.clue} 条有线索，`
            + `${voices.eval} 条只是评价（汇成话题小结），${voices.out} 条不属于座舱里的事（已过滤）。`}
          {write && ` 说同一件事的合成一个需求，共 ${write.written} 条 idea（有故事 ${write.story}、只有线索 ${write.clue}）。`}
        </p>
      )}
      {write?.warning && <p className="warn-line">{write.warning}</p>}

      <div className="toolbar" ref={toolbarRef}>
        <div className="toolbar-row">
          <div className="chip-row" role="group" aria-label="3.0 方向">
            <span className="chip-label">3.0 方向</span>
            <button className={`chip${state.dir ? "" : " on"}`} onClick={() => update({ dir: null })}>全部</button>
            {AGENT_DIRECTIONS.filter((d) => directionCounts.has(d)).map((d) => (
              <button key={d} className={`chip${state.dir === d ? " on" : ""}`} onClick={() => update({ dir: d })}>
                {d} {directionCounts.get(d)}
              </button>
            ))}
          </div>
        </div>
        <div className="toolbar-row">
          <div className="chip-row" role="group" aria-label="标记">
            <span className="chip-label">标记</span>
            <button className={`chip${state.marked ? "" : " on"}`} onClick={() => update({ marked: null })}>全部</button>
            <button className={`chip${state.marked === "marked" ? " on" : ""}`} onClick={() => update({ marked: "marked" })}>
              已标记 {markedIdeas.length}
            </button>
            <button className={`chip${state.marked === "unmarked" ? " on" : ""}`} onClick={() => update({ marked: "unmarked" })}>
              未标记
            </button>
          </div>
          <form className="idea-search" onSubmit={search} role="search">
            <label htmlFor="idea-q" className="visually-hidden">搜索 idea</label>
            <input id="idea-q" type="search" value={draft} onChange={(e) => setDraft(e.target.value)}
              placeholder="搜标题、需求、解法" maxLength={100} />
            <button type="submit" className="secondary"><Search size={13} aria-hidden="true" /></button>
          </form>
          <button
            type="button"
            className={`chip more-filters${moreOpen ? " open" : ""}`}
            aria-expanded={moreOpen}
            onClick={() => setMoreOpen(!moreOpen)}
          >
            <SlidersHorizontal size={12} aria-hidden="true" /> 更多筛选{hidden.length ? ` · ${hidden.length}` : ""}
            <ChevronDown size={12} aria-hidden="true" className={moreOpen ? "flip" : ""} />
          </button>
          {state.q && (
            <button className="chip on" onClick={() => update({ q: "" })} aria-label="清除关键词">
              关键词：{state.q} <X size={12} aria-hidden="true" />
            </button>
          )}
          {!moreOpen && hidden.map((f) => (
            <button key={f.key} className="chip on" onClick={f.clear} aria-label={`取消筛选 ${f.label}`}>
              {f.label} <X size={12} aria-hidden="true" />
            </button>
          ))}
        </div>
        {moreOpen && (
          <div className="more-filter-panel">
            {merged && (
              <div className="chip-row" role="group" aria-label="研究">
                <span className="chip-label">研究</span>
                <button className={`chip${state.study.length ? "" : " on"}`} onClick={() => update({ study: [] })}>全部</button>
                {merged.map((s) => {
                  const on = state.study.includes(s.id);
                  return (
                    <button key={s.id} className={`chip${on ? " on" : ""}`} aria-pressed={on} title={sourceLine(s).title}
                      onClick={() => update({ study: on ? state.study.filter((x) => x !== s.id) : [...state.study, s.id] })}>
                      {s.short_id} {s.cards}
                    </button>
                  );
                })}
              </div>
            )}
            <div className="chip-row" role="group" aria-label="来源车型">
              <span className="chip-label">来源车型</span>
              <button className={`chip${state.veh.length ? "" : " on"}`} onClick={() => update({ veh: [] })}>全部</button>
              {vehicles.map((v) => {
                const on = state.veh.includes(v.series_id);
                return (
                  <button key={v.series_id} className={`chip${on ? " on" : ""}`} aria-pressed={on}
                    onClick={() => update({ veh: on ? state.veh.filter((x) => x !== v.series_id) : [...state.veh, v.series_id] })}>
                    {v.name} {v.cards}
                  </button>
                );
              })}
            </div>
            {(state.plat || items.some((c) => hasXhs(c.sources))) && (
              <div className="chip-row" role="group" aria-label="平台">
                <span className="chip-label">平台</span>
                <button className={`chip${state.plat ? "" : " on"}`} onClick={() => update({ plat: null })}>全部</button>
                {PLATFORM_FILTERS.map((p) => (
                  <button key={p.id} className={`chip${state.plat === p.id ? " on" : ""}`} onClick={() => update({ plat: p.id })}>
                    {p.label} {items.filter((c) => matchesPlatform(c.sources, p.id)).length}
                  </button>
                ))}
              </div>
            )}
          </div>
        )}
        <div className="toolbar-row">
          <span className="meta">当前 {visible.length} 条 · 按用车场景分组</span>
          {groups.length > 1 && (
            <span className="group-actions">
              <button className="chip" onClick={closeAll} disabled={keys.every(isClosed)}>全部收起</button>
              <button className="chip" onClick={openAll} disabled={!keys.some(isClosed)}>全部展开</button>
            </span>
          )}
        </div>
      </div>

      {selecting && (
        <div className="export-bar">
          <span>已选 <b>{picked.size}</b> 条</span>
          <button className="secondary" onClick={() => setPicked(new Set(visible.map((c) => c.id)))}>全选当前 {visible.length} 条</button>
          <button className="secondary" onClick={() => setPicked(new Set(markedIdeas.map((c) => c.id)))} disabled={!markedIdeas.length}>
            勾选全部已标记的{markedIdeas.length ? `（${markedIdeas.length}）` : ""}
          </button>
          <button className="secondary" onClick={() => setPicked(new Set())} disabled={!picked.size}>清空</button>
          <button className="secondary" onClick={() => void actions.mark(pickedUnmarked)} disabled={!pickedUnmarked.length}
            title="把勾选的 idea 标记为入库候选（已经标过的不重复标）">
            把已勾选的标记上
          </button>
          <label className="check">
            <input type="checkbox" checked={nickname} onChange={(e) => setNickname(e.target.checked)} />
            包含车主昵称（场景库网页是公开的，勾选即公开）
          </label>
          <span className="spacer" />
          {picked.size > 0 ? renderExport(pickedIds, nickname, pickedEvidence) : <span className="meta">先勾选要导出的 idea</span>}
        </div>
      )}

      {visible.length === 0 && <p className="hint">当前筛选下没有 idea。</p>}
      {groups.map((g) => {
        const closed = isClosed(g.scene);
        const bodyId = `idea-group-${encodeURIComponent(g.scene)}`;
        const limit = limitOf(g.scene);
        const story = g.ideas.filter((c) => c.evidence_level === "story").length;
        return (
          <section className={`card-group idea-group${closed ? " collapsed" : ""}`} key={g.scene}>
            <h2 className="group-title">
              <button type="button" className="group-toggle" aria-expanded={!closed} aria-controls={bodyId}
                onClick={() => store.toggle(g.scene)}>
                <ChevronDown size={16} className="group-caret" aria-hidden="true" />
                <span className="group-name">{g.scene}</span>
                <span className="meta">{g.ideas.length} 条{story ? ` · 有故事 ${story}` : ""}</span>
              </button>
            </h2>
            {!closed && (
              <div className="idea-list" id={bodyId}>
                <div className="idea-head" aria-hidden="true">
                  <span>用户需求</span>
                  <span>解决方案</span>
                  <span />
                </div>
                {g.ideas.slice(0, limit).map((c) => (
                  <IdeaRow
                    key={c.id}
                    idea={c}
                    studyId={c.study_id ?? (typeof scope === "number" ? scope : 0)}
                    mark={marked.get(c.id)}
                    selectable={selecting}
                    selected={picked.has(c.id)}
                    onToggle={() => toggle(c.id)}
                    source={sources.get(c.study_id ?? -1)}
                    fullNo={Boolean(merged)}
                    from={from}
                  />
                ))}
                {g.ideas.length > limit && (
                  <button type="button" className="more-points" onClick={() => setLimits({ ...limits, [g.scene]: limit + BATCH })}>
                    <ChevronRight size={14} aria-hidden="true" /> 再显示 {Math.min(BATCH, g.ideas.length - limit)} 条（还有 {g.ideas.length - limit} 条）
                  </button>
                )}
              </div>
            )}
          </section>
        );
      })}

      <TopicSummaries topics={topics} merged={Boolean(merged)} />
    </>
  );
}
