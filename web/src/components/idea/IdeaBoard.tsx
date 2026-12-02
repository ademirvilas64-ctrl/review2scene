import { ChevronDown, ChevronRight, Search, X } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState, type MouseEvent, type ReactNode } from "react";
import { useLocation, useSearchParams } from "react-router";
import type { CardFace, CardMark, MergedStudy, StageNotes, StudyMarks, TopicSummary } from "../../api/types";
import { useCollapsed, useSessionValue } from "../../lib/collapse";
import { useDebounced } from "../../lib/debounce";
import { keepDrawer, withDrawer } from "../../lib/drawer";
import {
  AGENT_DIRECTIONS, groupIdeas, ideaDirection, ideaListSearch, matchesIdea, parseIdeaList, sceneDirectory, splitScene,
  type IdeaListState,
} from "../../lib/ideas";
import { hasXhs, matchesPlatform, PLATFORM_FILTERS } from "../../lib/platforms";
import { useScrollMemory } from "../../lib/scrollMemory";
import { sourceLine } from "../card/CardBoard";
import { useMarkActions } from "../marks/MarkProvider";
import IdeaDrawer from "./IdeaDrawer";
import IdeaRow from "./IdeaRow";
import TopicSummaries from "./TopicSummaries";
import { useIdeaDrawer } from "./useIdeaDrawer";

/** 合并查看时一组先画多少条（同 PLAN §7.10）：多了不卡 */
const BATCH = 60;
/** 页面上方被挡住的高度：分组标题滚到这条线以上算"正在看" */
const TOP_LINE = 120;

const groupId = (scene: string) => `idea-group-${encodeURIComponent(scene)}`;

/**
 * Idea 页的主体（PLAN §7.11 v4.15 / v4.16）：左边场景目录，右边一行筛选、勾选条、按 10 个用车场景分组的座舱 idea 长条、
 * 页底话题小结。点一条在右侧抽屉里打开详情，列表不动。
 * 分组点组名展开、收起；单个研究默认全部展开，合并查看默认全部收起、一组先画 60 条。单个研究和多研究合并查看共用。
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
  const drawer = useIdeaDrawer();
  const state = useMemo(() => parseIdeaList(sp), [sp]);
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const [nickname, setNickname] = useState(false);
  const [draft, setDraft] = useState(state.q);
  const typed = useDebounced(draft, 300);
  const [limits, setLimits] = useSessionValue<Record<string, number>>(`r2s:idea-limits:${scope}`, {});
  const toolbarRef = useRef<HTMLDivElement>(null);
  useScrollMemory(true, true);

  const update = useCallback(
    (patch: Partial<IdeaListState>) => {
      setSp((prev) => keepDrawer(prev, new URLSearchParams(ideaListSearch({ ...parseIdeaList(prev), ...patch }))), { replace: true });
      const el = toolbarRef.current;
      if (el) {
        const top = Math.max(0, el.getBoundingClientRect().top + window.scrollY - 12);
        if (window.scrollY > top) window.scrollTo({ top });
      }
    },
    [setSp],
  );

  // 关键词边打边搜（停 0.3 秒）
  useEffect(() => {
    if (typed.trim() !== state.q) update({ q: typed });
  }, [typed]);
  useEffect(() => setDraft((d) => (d.trim() === state.q ? d : state.q)), [state.q]);

  const marked = useMemo(() => new Map<number, CardMark>((marks?.marks ?? []).map((m) => [m.card_id, m])), [marks]);
  const sources = useMemo(() => new Map((merged ?? []).map((s) => [s.id, sourceLine(s)])), [merged]);
  const visible = useMemo(() => items.filter((c) => matchesIdea(c, state, marked)), [items, state, marked]);
  const groups = useMemo(() => groupIdeas(visible, sceneOrder), [visible, sceneOrder]);
  const directory = useMemo(
    () => sceneDirectory(sceneOrder, new Map(groups.map((g) => [g.scene, g.ideas.length]))),
    [sceneOrder, groups],
  );
  const store = useCollapsed(scope, "idea-scene");
  const keys = groups.map((g) => g.scene);
  // 合并查看默认全部收起：记下来的是「展开了哪几组」
  const isClosed = (key: string) => (merged ? !store.collapsed.has(key) : store.collapsed.has(key));
  const closeAll = () => (merged ? store.expandAll() : store.collapseAll(keys));
  const openAll = () => (merged ? store.collapseAll(keys) : store.expandAll());
  const limitOf = (key: string) => (merged ? limits[key] ?? BATCH : Infinity);

  // 抽屉的上一条 / 下一条按列表现在的顺序
  const sequence = useMemo(() => groups.flatMap((g) => g.ideas.map((c) => c.no)), [groups]);
  const current = drawer.idea;
  const currentGroup = current ? groups.find((g) => g.ideas.some((c) => c.no === current)) : undefined;

  // 抽屉翻到收起的组、或「再显示」之外的那条：把组打开、多画几条，再把这一条挪进屏幕
  useEffect(() => {
    if (!current || !currentGroup) return;
    if (isClosed(currentGroup.scene)) store.toggle(currentGroup.scene);
    const at = currentGroup.ideas.findIndex((c) => c.no === current);
    const limit = limitOf(currentGroup.scene);
    if (at >= limit) setLimits({ ...limits, [currentGroup.scene]: at + 1 + BATCH - ((at + 1) % BATCH) });
    const timer = window.setTimeout(() => {
      document.querySelector(`[data-card="${CSS.escape(current)}"]`)?.scrollIntoView({ block: "nearest" });
    }, 30);
    return () => window.clearTimeout(timer);
  }, [current, currentGroup?.scene]);

  // 目录：滚动时高亮正在看的那一组
  const [reading, setReading] = useState<string | null>(null);
  useEffect(() => {
    let frame = 0;
    const onScroll = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        let now: string | null = null;
        for (const g of groups) {
          const el = document.getElementById(groupId(g.scene));
          if (el && el.getBoundingClientRect().top <= TOP_LINE) now = g.scene;
        }
        setReading(now ?? groups[0]?.scene ?? null);
      });
    };
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => {
      cancelAnimationFrame(frame);
      window.removeEventListener("scroll", onScroll);
    };
  }, [groups]);

  function jump(scene: string) {
    if (isClosed(scene)) store.toggle(scene);
    requestAnimationFrame(() => {
      const el = document.getElementById(groupId(scene));
      if (el) window.scrollTo({ top: el.getBoundingClientRect().top + window.scrollY - 16, behavior: "smooth" });
    });
  }

  const directionCounts = useMemo(() => {
    const counts = new Map<string, number>();
    for (const c of items) counts.set(ideaDirection(c), (counts.get(ideaDirection(c)) ?? 0) + 1);
    return counts;
  }, [items]);
  const showPlatform = Boolean(state.plat) || items.some((c) => hasXhs(c.sources));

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

  // 点列表的空白处关掉抽屉（点长条是换一条，点按钮、输入框各管各的）
  function blankClick(e: MouseEvent) {
    if (!current) return;
    if ((e.target as HTMLElement).closest(".idea-row, button, a, input, select, label, summary")) return;
    drawer.close();
  }

  const filtered = Boolean(state.q || state.dir || state.veh.length || state.plat || state.marked || state.study.length);
  const write = notes?.write_idea;

  return (
    <div className="idea-board">
      <nav className="scene-dir" aria-label="用车场景目录">
        <div className="scene-dir-head">
          <span>用车场景</span>
          {groups.length > 1 && (
            <span className="scene-dir-actions">
              <button type="button" className="link-button" onClick={openAll} disabled={!keys.some(isClosed)}>全部展开</button>
              <button type="button" className="link-button" onClick={closeAll} disabled={keys.every(isClosed)}>全部收起</button>
            </span>
          )}
        </div>
        {directory.map((d) => {
          const item = (scene: string, label: string, count: number) => (
            <button
              key={scene}
              type="button"
              className={`scene-dir-item${count ? "" : " zero"}${reading === scene ? " on" : ""}`}
              disabled={!count}
              onClick={() => jump(scene)}
              title={count ? `跳到「${scene}」` : "当前筛选下这个场景没有 idea"}
            >
              <span>{label}</span>
              <span className="scene-dir-count">{count}</span>
            </button>
          );
          // 通用 / 特殊场景只有一个，不再分一层
          if (d.domain === "通用" && d.scenes.length === 1) {
            return <div key={d.domain} className="scene-dir-group">{item(d.scenes[0].scene, d.scenes[0].label, d.count)}</div>;
          }
          return (
            <div key={d.domain} className="scene-dir-group">
              <div className={`scene-dir-domain${d.count ? "" : " zero"}`}>
                <span>{d.domain}</span>
                <span className="scene-dir-count">{d.count}</span>
              </div>
              {d.scenes.map((x) => item(x.scene, x.label, x.count))}
            </div>
          );
        })}
      </nav>

      <div className="idea-main" onClick={blankClick}>
        {write?.warning && <p className="warn-line">{write.warning}</p>}
        <div className="idea-filters" ref={toolbarRef}>
          <label className="idea-search">
            <Search size={13} aria-hidden="true" />
            <input type="search" value={draft} onChange={(e) => setDraft(e.target.value)}
              placeholder="搜标题、需求、解法" maxLength={100} aria-label="搜索 idea" />
          </label>
          <select value={state.dir ?? ""} onChange={(e) => update({ dir: e.target.value || null })} aria-label="3.0 方向">
            <option value="">3.0 方向：全部</option>
            {AGENT_DIRECTIONS.filter((d) => directionCounts.has(d) || state.dir === d).map((d) => (
              <option key={d} value={d}>{d}（{directionCounts.get(d) ?? 0}）</option>
            ))}
          </select>
          {merged && merged.length > 1 && (
            <select value={state.study[0] ?? ""} aria-label="研究"
              onChange={(e) => update({ study: e.target.value ? [Number(e.target.value)] : [] })}>
              <option value="">研究：全部</option>
              {merged.map((s) => <option key={s.id} value={s.id}>{sourceLine(s).text}（{s.cards}）</option>)}
            </select>
          )}
          {vehicles.length > 1 && (
            <select value={state.veh[0] ?? ""} aria-label="来源车型"
              onChange={(e) => update({ veh: e.target.value ? [Number(e.target.value)] : [] })}>
              <option value="">车型：全部</option>
              {vehicles.map((v) => <option key={v.series_id} value={v.series_id}>{v.name}（{v.cards}）</option>)}
            </select>
          )}
          {showPlatform && (
            <select value={state.plat ?? ""} aria-label="平台"
              onChange={(e) => update({ plat: (e.target.value || null) as IdeaListState["plat"] })}>
              <option value="">平台：全部</option>
              {PLATFORM_FILTERS.map((p) => (
                <option key={p.id} value={p.id}>{p.label}（{items.filter((c) => matchesPlatform(c.sources, p.id)).length}）</option>
              ))}
            </select>
          )}
          <label className="check">
            <input type="checkbox" checked={state.marked === "marked"}
              onChange={(e) => update({ marked: e.target.checked ? "marked" : null })} />
            只看已标记{markedIdeas.length ? `（${markedIdeas.length}）` : ""}
          </label>
          {filtered && (
            <button type="button" className="link-button" onClick={() => {
              setDraft("");
              update({ q: "", dir: null, veh: [], plat: null, marked: null, study: [] });
            }}>
              <X size={12} aria-hidden="true" /> 清空筛选
            </button>
          )}
          <span className="spacer" />
          <span className="meta">{filtered ? `筛出 ${visible.length} 条 / 共 ${items.length} 条` : `${visible.length} 条`}</span>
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
          const bodyId = `idea-body-${encodeURIComponent(g.scene)}`;
          const limit = limitOf(g.scene);
          const story = g.ideas.filter((c) => c.evidence_level === "story").length;
          const { domain, label } = splitScene(g.scene);
          return (
            <section className={`card-group idea-group${closed ? " collapsed" : ""}`} key={g.scene} id={groupId(g.scene)}>
              <h2 className="group-title">
                <button type="button" className="group-toggle" aria-expanded={!closed} aria-controls={bodyId}
                  onClick={() => store.toggle(g.scene)}>
                  <ChevronDown size={16} className="group-caret" aria-hidden="true" />
                  <span className="group-name">{domain === label ? label : `${domain} · ${label}`}</span>
                  <span className="meta">{g.ideas.length} 条{story ? ` · 有故事 ${story}` : ""}</span>
                </button>
              </h2>
              {!closed && (
                <div className="idea-list" id={bodyId}>
                  <div className="idea-head" aria-hidden="true">
                    <span>用户需求</span>
                    <span>车主原声</span>
                    <span />
                  </div>
                  {g.ideas.slice(0, limit).map((c) => (
                    <IdeaRow
                      key={c.id}
                      idea={c}
                      href={`${location.pathname}?${withDrawer(sp, c.no)}`}
                      mark={marked.get(c.id)}
                      active={c.no === current}
                      selectable={selecting}
                      selected={picked.has(c.id)}
                      onToggle={() => toggle(c.id)}
                      onOpen={() => (current ? drawer.go(c.no) : drawer.open(c.no))}
                      source={sources.get(c.study_id ?? -1)}
                      fullNo={Boolean(merged)}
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
      </div>

      {current && (
        <IdeaDrawer
          cardNo={current}
          sequence={sequence}
          detail={drawer.detail}
          onDetail={drawer.setDetail}
          onNavigate={drawer.go}
          onClose={drawer.close}
        />
      )}
    </div>
  );
}
