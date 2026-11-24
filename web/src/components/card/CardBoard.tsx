import { AlertTriangle, ChevronDown, ChevronRight, SlidersHorizontal, X } from "lucide-react";
import { useMemo, useRef, useState, type ReactNode } from "react";
import { useLocation, useSearchParams } from "react-router";
import type {
  CardFace as Card, CardList, CardMark, Coverage, MergedStudy, StageNotes, StudyMarks,
} from "../../api/types";
import { useCollapsed, useSessionValue } from "../../lib/collapse";
import { GENERAL_SCENE, groupCards, needOf, sceneText, type PointGroup } from "../../lib/grouping";
import { hasXhs, matchesPlatform, PLATFORM_FILTERS } from "../../lib/platforms";
import { usePref } from "../../lib/prefs";
import { useScrollMemory } from "../../lib/scrollMemory";
import { GROUPS, listSearch, parseList, type GroupBy, type ListState } from "../../lib/urlState";
import { useMarkActions } from "../marks/MarkProvider";
import CardFace from "./CardFace";

const TYPES = ["好评", "值得分享", "不满", "不及预期"];
const RELATIONS = ["新卡", "有相关", "补证据"];
/** 合并查看时一组先画多少张（PLAN §7.10）：卡多了不卡 */
const BATCH = 60;

function matches(card: Card, s: ListState, marked: Map<number, CardMark>): boolean {
  if (s.polarity && card.polarity !== s.polarity && card.direction !== s.polarity) return false;
  if (s.relation && card.relation !== s.relation) return false;
  if (s.veh.length && !card.vehicles.some((v) => s.veh.includes(v.series_id))) return false;
  if (s.theme && card.theme !== s.theme) return false;
  if (s.need && needOf(card) !== s.need) return false;
  if (s.marked && marked.has(card.id) !== (s.marked === "marked")) return false;
  if (s.study.length && !s.study.includes(card.study_id ?? -1)) return false;
  if (!matchesPlatform(card.sources, s.plat)) return false;
  return true;
}

function Bars({ title, items, total, wide }: {
  title: string; items: { name: string; count: number }[]; total: number; wide?: boolean;
}) {
  return (
    <div className={`cov-block${wide ? " wide" : ""}`}>
      <div className="cov-title">{title}</div>
      {items.slice(0, 8).map((d) => (
        <div className="cov-row" key={d.name}>
          <span className="cov-name" title={d.name}>{d.name}</span>
          <span className="cov-bar">
            <span style={{ width: `${total ? (d.count / total) * 100 : 0}%` }} />
          </span>
          <span className="cov-num">{d.count}</span>
        </div>
      ))}
    </div>
  );
}

/** 分布图（PLAN §7.3 v4.14）：默认收成一行摘要，展开后同以前；展开没有记在这台浏览器上。 */
function CoveragePanel({ coverage, notes, items }: { coverage: Coverage; notes: StageNotes; items: Card[] }) {
  const [open, setOpen] = usePref("cards:coverage", false);
  const sectionTotal = coverage.section.reduce((s, d) => s + d.count, 0);
  const write = notes.write_card;
  const theme = notes.theme_cell;
  const general = items.filter((c) => c.scene === GENERAL_SCENE).length;
  const summary = [
    ...coverage.direction.map((d) => `${d.name} ${d.count}`),
    `场景卡 ${items.length - general}`,
    `通用卡 ${general}`,
  ].join(" · ");
  if (!open) {
    return (
      <section className="coverage collapsed">
        <span className="meta">分布：</span>
        <span className="cov-summary">{summary}</span>
        {coverage.warnings.length > 0 && (
          <span className="warn-line inline" title={coverage.warnings.join("\n")}>
            <AlertTriangle size={13} aria-hidden="true" /> {coverage.warnings.length} 条偏斜提示
          </span>
        )}
        <button type="button" className="chip" onClick={() => setOpen(true)} aria-expanded={false}>
          展开分布图 <ChevronDown size={12} aria-hidden="true" />
        </button>
      </section>
    );
  }
  return (
    <section className="coverage">
      <p className="cov-head">
        <span className="meta">分布：{summary}</span>
        <button type="button" className="chip" onClick={() => setOpen(false)} aria-expanded>
          收起分布图
        </button>
      </p>
      <div className="cov-grid">
        <Bars title="体验方向" items={coverage.direction} total={coverage.total} />
        <Bars title="定位" items={coverage.domain} total={coverage.total} />
        <Bars title="需求类别（价值主题）" items={coverage.value_theme} total={coverage.total} />
        <Bars title="用车场景" items={coverage.scene} total={coverage.total} wide />
        <Bars title="来源分段（引文条数）" items={coverage.section} total={sectionTotal} />
      </div>
      {coverage.warnings.map((w) => (
        <p className="warn-line" key={w}>
          <AlertTriangle size={14} aria-hidden="true" /> {w}
        </p>
      ))}
      {(write || theme) && (
        <p className="meta">
          {theme && (theme.specific !== undefined
            ? `抽到 ${theme.experiences} 条体验：${theme.specific} 条归到具体用车场景，${theme.general ?? 0} 条属于补能、停车等特殊情形，${theme.no_scene} 条没说明场景。`
            : `抽到 ${theme.experiences} 条体验，${theme.with_scene} 条说明了场景、${theme.no_scene} 条没说明。`)}
          {write && (write.threshold === undefined
            ? ` 出卡 ${write.written} 张。`
            : write.scene_threshold !== undefined
              ? ` 出卡 ${write.written} 张：场景卡 ${write.scene_written ?? 0} 张（同一主题、同一用车场景至少 ${write.scene_threshold} 位车主），` +
                `通用卡 ${write.general ?? 0} 张（同一要点至少 ${write.threshold} 位车主，${write.no_scene ?? 0} 张车主大多没说明场景）。`
              : ` 出卡门槛 ${write.threshold} 位车主（同一要点、同一方向），${write.points} 个要点达到门槛，出卡 ${write.written} 张，` +
                (write.general !== undefined
                  ? `其中通用卡 ${write.general} 张（${write.no_scene ?? 0} 张车主大多没说明场景）。`
                  : `其中场景未说明 ${write.no_scene ?? 0} 张。`))}
          {notes.relate?.warning && ` ${notes.relate.warning}。`}
        </p>
      )}
      {(write?.warning || write?.shortfall) && <p className="warn-line">{write.warning || write.shortfall}</p>}
    </section>
  );
}

/** 合并查看时卡顶上的来源行：「R2S-6 · 蔚来 ES8」「R2S-8 · ES8 等 3 款」。 */
export function sourceLine(study: MergedStudy): { text: string; title: string } {
  const names = study.vehicles;
  const vehicles = names.length > 1 ? `${names[0]} 等 ${names.length} 款` : names[0] ?? "";
  return {
    text: vehicles ? `${study.short_id} · ${vehicles}` : study.short_id,
    title: `来源：研究 ${study.short_id}${names.length ? `（${names.join("、")}）` : ""}`,
  };
}

/**
 * 场景卡列表的主体：分布图、筛选条、勾选条、分组后的卡片（PLAN §7.3）。
 * 单个研究的场景卡页和多研究合并查看页（PLAN §7.10 v4.12）共用；合并查看时多一行「研究」筛选、
 * 卡顶上多一行来源、编号写全，分组默认收起、一组先画 60 张。
 */
export default function CardBoard({
  data,
  scope,
  merged,
  selecting,
  marks,
  renderExport,
}: {
  data: Omit<CardList, "study">;
  /** 收起状态记在谁名下：单个研究是研究 id，合并查看是那一组研究 */
  scope: number | string;
  merged?: MergedStudy[];
  selecting: boolean;
  marks: StudyMarks | undefined;
  /** 勾选条右边的导出按钮：选中的卡、是否带昵称、其中几张是补证据 */
  renderExport: (cardIds: number[], nickname: boolean, evidence: number) => ReactNode;
}) {
  const [sp, setSp] = useSearchParams();
  const location = useLocation();
  const actions = useMarkActions();
  const state = useMemo(() => parseList(sp), [sp]);
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const [nickname, setNickname] = useState(false);
  const [limits, setLimits] = useSessionValue<Record<string, number>>(`r2s:limits:${scope}`, {});
  const [faceMode, setFaceMode] = usePref<"summary" | "full">("cards:face", "summary");
  const [moreOpen, setMoreOpen] = usePref("cards:more-filters", false);
  // 摘要模式下单独展开的卡，和分组收起一样记在本标签页里
  const openFaces = useCollapsed(scope, "faces:open");
  const toolbarRef = useRef<HTMLDivElement>(null);
  // 返回列表时回到原来那张卡（v4.14）；CardBoard 只在有数据时才画
  useScrollMemory(true, true);

  // 切换筛选、分组（v4.14）：回到卡片列表开头（筛选条的位置），不停在原来的半中间
  const update = (patch: Partial<ListState>) => {
    setSp(new URLSearchParams(listSearch({ ...state, ...patch })), { replace: true });
    const el = toolbarRef.current;
    if (el) {
      const top = Math.max(0, el.getBoundingClientRect().top + window.scrollY - 12);
      if (window.scrollY > top) window.scrollTo({ top });
    }
  };

  const marked = useMemo(() => new Map((marks?.marks ?? []).map((m) => [m.card_id, m])), [marks]);
  const sources = useMemo(() => new Map((merged ?? []).map((s) => [s.id, sourceLine(s)])), [merged]);
  const visible = useMemo(() => data.items.filter((c) => matches(c, state, marked)), [data, state, marked]);
  const groups = useMemo(
    () => groupCards(visible, state.group, data.themes, data.scene_order),
    [visible, state.group, data.themes, data.scene_order],
  );
  const store = useCollapsed(scope, state.group);
  // 按主题分组时展开的相似卡、展开的"其余要点"（PLAN §7.3 v4.8），和分组收起一样记在本标签页里
  const openPoints = useCollapsed(scope, "theme:points");
  const openMore = useCollapsed(scope, "theme:more");
  const grouped = state.group !== "none";
  // 合并查看默认全部收起：记下来的是「展开了哪几组」
  const isClosed = (key: string) => grouped && (merged ? !store.collapsed.has(key) : store.collapsed.has(key));
  const keys = groups.map((g) => g.key);
  const closeAll = () => (merged ? store.expandAll() : store.collapseAll(keys));
  const openAll = () => (merged ? store.collapseAll(keys) : store.expandAll());
  const limitOf = (key: string) => (merged ? limits[key] ?? BATCH : Infinity);
  const showMore = (key: string) => setLimits({ ...limits, [key]: (limits[key] ?? BATCH) + BATCH });

  const vehName = new Map(data.vehicles.map((v) => [v.series_id, v.name]));
  const studyName = new Map((merged ?? []).map((m) => [m.id, m.short_id]));
  type ActiveFilter = { key: string; label: string; clear: () => void };
  const pinned: ActiveFilter[] = [
    ...(state.theme ? [{ key: "theme", label: `主题：${state.theme}`, clear: () => update({ theme: null }) }] : []),
    ...(state.need ? [{ key: "need", label: `需求类别：${state.need}`, clear: () => update({ need: null }) }] : []),
  ];
  const hiddenActive: ActiveFilter[] = [
    ...state.study.map((id) => ({
      key: `st${id}`, label: `研究：${studyName.get(id) ?? id}`,
      clear: () => update({ study: state.study.filter((x) => x !== id) }),
    })),
    ...(state.relation ? [{ key: "rel", label: `与场景库：${state.relation}`, clear: () => update({ relation: null }) }] : []),
    ...state.veh.map((id) => ({
      key: `veh${id}`, label: `来源车型：${vehName.get(id) ?? id}`,
      clear: () => update({ veh: state.veh.filter((x) => x !== id) }),
    })),
    ...(state.plat
      ? [{ key: "plat", label: `平台：${PLATFORM_FILTERS.find((p) => p.id === state.plat)?.label ?? state.plat}`, clear: () => update({ plat: null }) }]
      : []),
  ];

  const from = location.pathname + location.search;
  const markedCards = data.items.filter((c) => marked.has(c.id));
  const pickedIds = [...picked];
  const pickedEvidence = data.items.filter((c) => picked.has(c.id) && c.relation === "补证据").length;
  const pickedUnmarked = pickedIds.filter((id) => !marked.has(id));

  function toggle(id: number) {
    setPicked((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function face(c: Card, key: string, fold?: ReactNode) {
    return (
      <CardFace
        key={key}
        card={c}
        studyId={c.study_id ?? (typeof scope === "number" ? scope : 0)}
        selectable={selecting}
        selected={picked.has(c.id)}
        onToggle={() => toggle(c.id)}
        fold={fold}
        mark={marked.get(c.id)}
        source={sources.get(c.study_id ?? -1)}
        fullNo={Boolean(merged)}
        from={from}
        compact={faceMode === "summary" && !openFaces.collapsed.has(c.no)}
        onToggleFace={faceMode === "summary" ? () => openFaces.toggle(c.no) : undefined}
        hideScene={state.group === "scene"}
        hideNeed={state.group === "value"}
      />
    );
  }

  function moreButton(key: string, left: number) {
    return (
      <button type="button" key="batch" className="more-points" onClick={() => showMore(key)}>
        <ChevronRight size={14} aria-hidden="true" /> 再显示 {Math.min(BATCH, left)} 张（还有 {left} 张）
      </button>
    );
  }

  /** 按主题分组：主题内只露出前几张，其余折叠；v4.10 前同一要点的场景版本收在代表卡下面。 */
  function renderPoints(themeKey: string, points: PointGroup[]) {
    const showAll = openMore.collapsed.has(themeKey);
    const limit = Math.max(limitOf(themeKey), data.visible_points);
    const shown = showAll ? points.slice(0, limit) : points.slice(0, data.visible_points);
    const hidden = points.slice(data.visible_points);
    const out: ReactNode[] = [];
    for (const p of shown) {
      const open = openPoints.collapsed.has(p.key);
      const fold = p.rest.length > 0 && (
        <button
          type="button"
          className="cf-fold"
          aria-expanded={open}
          onClick={() => openPoints.toggle(p.key)}
        >
          {open ? <ChevronDown size={13} aria-hidden="true" /> : <ChevronRight size={13} aria-hidden="true" />}
          {open ? "收起" : "还有"} {p.rest.length} 张同一要点的卡：{p.rest.map((c) => sceneText(c)).join(" · ")}
        </button>
      );
      out.push(face(p.lead, p.lead.no, fold || undefined));
      if (open) for (const c of p.rest) out.push(face(c, c.no));
    }
    if (showAll && points.length > limit) out.push(moreButton(themeKey, points.length - limit));
    if (hidden.length) {
      const cards = hidden.reduce((n, p) => n + 1 + p.rest.length, 0);
      out.push(
        <button
          type="button"
          key="more"
          className="more-points"
          aria-expanded={showAll}
          onClick={() => openMore.toggle(themeKey)}
        >
          {showAll ? <ChevronDown size={14} aria-hidden="true" /> : <ChevronRight size={14} aria-hidden="true" />}
          {showAll ? "收起" : `其余 ${cards} 张卡`}
        </button>,
      );
    }
    return out;
  }

  function renderCards(groupKey: string, cards: Card[]) {
    const limit = limitOf(groupKey);
    const out: ReactNode[] = cards.slice(0, limit).map((c) => face(c, `${groupKey}-${c.id}`));
    if (cards.length > limit) out.push(moreButton(groupKey, cards.length - limit));
    return out;
  }

  return (
    <>
      <CoveragePanel coverage={data.coverage} notes={data.notes} items={data.items} />

      <div className="toolbar" ref={toolbarRef}>
        <div className="toolbar-row">
          <div className="chip-row" role="group" aria-label="类型">
            <span className="chip-label">类型</span>
            <button className={`chip${state.polarity ? "" : " on"}`} onClick={() => update({ polarity: null })}>全部</button>
            {TYPES.map((t) => (
              <button key={t} className={`chip${state.polarity === t ? " on" : ""}`} onClick={() => update({ polarity: t })}>
                {t}
              </button>
            ))}
          </div>
          <div className="chip-row" role="group" aria-label="标记">
            <span className="chip-label">标记</span>
            <button className={`chip${state.marked ? "" : " on"}`} onClick={() => update({ marked: null })}>全部</button>
            <button className={`chip${state.marked === "marked" ? " on" : ""}`} onClick={() => update({ marked: "marked" })}>
              已标记 {markedCards.length}
            </button>
            <button className={`chip${state.marked === "unmarked" ? " on" : ""}`} onClick={() => update({ marked: "unmarked" })}>
              未标记
            </button>
          </div>
          <button
            type="button"
            className={`chip more-filters${moreOpen ? " open" : ""}`}
            aria-expanded={moreOpen}
            onClick={() => setMoreOpen(!moreOpen)}
          >
            <SlidersHorizontal size={12} aria-hidden="true" /> 更多筛选{hiddenActive.length ? ` · ${hiddenActive.length}` : ""}
            <ChevronDown size={12} aria-hidden="true" className={moreOpen ? "flip" : ""} />
          </button>
          {[...pinned, ...(moreOpen ? [] : hiddenActive)].map((f) => (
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
                    <button
                      key={s.id}
                      className={`chip${on ? " on" : ""}`}
                      aria-pressed={on}
                      title={sourceLine(s).title}
                      onClick={() => update({ study: on ? state.study.filter((x) => x !== s.id) : [...state.study, s.id] })}
                    >
                      {s.short_id} {s.cards}
                    </button>
                  );
                })}
              </div>
            )}
            <div className="chip-row" role="group" aria-label="与场景库关系">
              <span className="chip-label">与场景库</span>
              <button className={`chip${state.relation ? "" : " on"}`} onClick={() => update({ relation: null })}>全部</button>
              {RELATIONS.map((r) => (
                <button key={r} className={`chip${state.relation === r ? " on" : ""}`} onClick={() => update({ relation: r })}>
                  {r} {data.items.filter((c) => c.relation === r).length}
                </button>
              ))}
            </div>
            <div className="chip-row" role="group" aria-label="来源车型">
              <span className="chip-label">来源车型</span>
              <button className={`chip${state.veh.length ? "" : " on"}`} onClick={() => update({ veh: [] })}>全部</button>
              {data.vehicles.map((v) => {
                const on = state.veh.includes(v.series_id);
                return (
                  <button
                    key={v.series_id}
                    className={`chip${on ? " on" : ""}`}
                    aria-pressed={on}
                    onClick={() => update({ veh: on ? state.veh.filter((x) => x !== v.series_id) : [...state.veh, v.series_id] })}
                  >
                    {v.name} {v.cards}
                  </button>
                );
              })}
            </div>
            {(state.plat || data.items.some((c) => hasXhs(c.sources))) && (
              <div className="chip-row" role="group" aria-label="平台">
                <span className="chip-label">平台</span>
                <button className={`chip${state.plat ? "" : " on"}`} onClick={() => update({ plat: null })}>全部</button>
                {PLATFORM_FILTERS.map((p) => (
                  <button key={p.id} className={`chip${state.plat === p.id ? " on" : ""}`} onClick={() => update({ plat: p.id })}>
                    {p.label} {data.items.filter((c) => matchesPlatform(c.sources, p.id)).length}
                  </button>
                ))}
              </div>
            )}
          </div>
        )}
        <div className="toolbar-row">
          <div className="chip-row">
            <label className="chip-label" htmlFor="group-by">分组</label>
            <select
              id="group-by"
              className="group-select"
              value={state.group}
              onChange={(e) => update({ group: e.target.value as GroupBy })}
            >
              {GROUPS.map((g) => (
                <option key={g.id} value={g.id}>{g.label}</option>
              ))}
            </select>
            <span className="meta">当前 {visible.length} 张</span>
            {grouped && groups.length > 1 && (
              <span className="group-actions">
                <button className="chip" onClick={closeAll} disabled={keys.every(isClosed)}>全部收起</button>
                <button className="chip" onClick={openAll} disabled={!keys.some(isClosed)}>全部展开</button>
              </span>
            )}
          </div>
          <span className="spacer" />
          <div className="seg face-toggle" role="group" aria-label="卡面">
            <span className="chip-label">卡面</span>
            <button className={faceMode === "summary" ? "on" : ""} aria-pressed={faceMode === "summary"} onClick={() => { setFaceMode("summary"); openFaces.expandAll(); }}>
              摘要
            </button>
            <button className={faceMode === "full" ? "on" : ""} aria-pressed={faceMode === "full"} onClick={() => setFaceMode("full")}>
              完整
            </button>
          </div>
        </div>
      </div>

      {selecting && (
        <div className="export-bar">
          <span>已选 <b>{picked.size}</b> 张</span>
          <button className="secondary" onClick={() => setPicked(new Set(visible.map((c) => c.id)))}>全选当前 {visible.length} 张</button>
          <button
            className="secondary"
            onClick={() => setPicked(new Set(markedCards.map((c) => c.id)))}
            disabled={!markedCards.length}
          >
            勾选全部已标记的{markedCards.length ? `（${markedCards.length}）` : ""}
          </button>
          <button className="secondary" onClick={() => setPicked(new Set())} disabled={!picked.size}>清空</button>
          <button
            className="secondary"
            onClick={() => void actions.mark(pickedUnmarked)}
            disabled={!pickedUnmarked.length}
            title="把勾选的卡标记为入库候选（已经标过的不重复标）"
          >
            把已勾选的标记上
          </button>
          <label className="check">
            <input type="checkbox" checked={nickname} onChange={(e) => setNickname(e.target.checked)} />
            包含车主昵称（场景库网页是公开的，勾选即公开）
          </label>
          <span className="spacer" />
          {picked.size > 0 ? renderExport(pickedIds, nickname, pickedEvidence) : <span className="meta">先勾选要导出的卡</span>}
        </div>
      )}
      {selecting && (
        <p className="meta export-note">
          补证据卡不作为新卡导出：XLSX 里在"追加证据清单"工作表，CSV 另有一个清单文件，stories.json 里不含。
        </p>
      )}

      {visible.length === 0 && <p className="hint">当前筛选下没有卡片。</p>}
      {groups.map((g) => {
        const closed = isClosed(g.key);
        const bodyId = `group-${encodeURIComponent(g.key)}`;
        return (
          <section className={`card-group${closed ? " collapsed" : ""}`} key={g.key}>
            {grouped && (
              <h2 className="group-title">
                <button
                  type="button"
                  className="group-toggle"
                  aria-expanded={!closed}
                  aria-controls={bodyId}
                  onClick={() => store.toggle(g.key)}
                >
                  <ChevronDown size={16} className="group-caret" aria-hidden="true" />
                  <span className="group-name">{g.title}</span> <span className="meta">{g.subtitle}</span>
                </button>
              </h2>
            )}
            {!closed && (
              <div className="card-grid" id={bodyId}>
                {g.points ? renderPoints(g.key, g.points) : renderCards(g.key, g.cards)}
              </div>
            )}
          </section>
        );
      })}
    </>
  );
}
