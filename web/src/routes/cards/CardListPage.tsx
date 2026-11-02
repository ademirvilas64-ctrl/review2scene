import { AlertTriangle, ChevronDown, ChevronRight, Download, X } from "lucide-react";
import { useMemo, useState, type ReactNode } from "react";
import { Link, useParams, useSearchParams } from "react-router";
import { exportUrl, useStudyCards } from "../../api/queries";
import type { CardFace as Card, Coverage, StageNotes } from "../../api/types";
import CardFace from "../../components/card/CardFace";
import StudyTabs from "../../components/StudyTabs";
import { useCollapsed } from "../../lib/collapse";
import { groupCards, sceneText, type PointGroup } from "../../lib/grouping";
import { GROUPS, listSearch, parseList, type GroupBy, type ListState } from "../../lib/urlState";

const TYPES = ["好评", "值得分享", "不满", "不及预期"];
const RELATIONS = ["新卡", "有相关", "补证据"];

function matches(card: Card, s: ListState): boolean {
  if (s.polarity && card.polarity !== s.polarity && card.direction !== s.polarity) return false;
  if (s.relation && card.relation !== s.relation) return false;
  if (s.veh.length && !card.vehicles.some((v) => s.veh.includes(v.series_id))) return false;
  if (s.theme && card.theme !== s.theme) return false;
  return true;
}

function Bars({ title, items, total }: { title: string; items: { name: string; count: number }[]; total: number }) {
  return (
    <div className="cov-block">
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

function CoveragePanel({ coverage, notes }: { coverage: Coverage; notes: StageNotes }) {
  const sectionTotal = coverage.section.reduce((s, d) => s + d.count, 0);
  const write = notes.write_card;
  const theme = notes.theme_cell;
  return (
    <section className="coverage">
      <div className="cov-grid">
        <Bars title="体验方向" items={coverage.direction} total={coverage.total} />
        <Bars title="定位" items={coverage.domain} total={coverage.total} />
        <Bars title="价值主题" items={coverage.value_theme} total={coverage.total} />
        <Bars title="用车阶段" items={coverage.stage} total={coverage.total} />
        <Bars title="来源分段（引文条数）" items={coverage.section} total={sectionTotal} />
      </div>
      {coverage.warnings.map((w) => (
        <p className="warn-line" key={w}>
          <AlertTriangle size={14} aria-hidden="true" /> {w}
        </p>
      ))}
      {(write || theme) && (
        <p className="meta">
          {theme && `抽到 ${theme.experiences} 条体验，${theme.with_scene} 条说明了场景、${theme.no_scene} 条没说明。`}
          {write && (write.threshold !== undefined
            ? ` 出卡门槛 ${write.threshold} 位车主（同一要点、同一方向），${write.points} 个要点达到门槛，出卡 ${write.written} 张，其中场景未说明 ${write.no_scene ?? 0} 张。`
            : ` 出卡 ${write.written} 张。`)}
          {notes.relate?.warning && ` ${notes.relate.warning}。`}
        </p>
      )}
      {(write?.warning || write?.shortfall) && <p className="warn-line">{write.warning || write.shortfall}</p>}
    </section>
  );
}

export default function CardListPage() {
  const studyId = Number(useParams().id);
  const [sp, setSp] = useSearchParams();
  const state = parseList(sp);
  const { data, isLoading, error } = useStudyCards(studyId);
  const [selecting, setSelecting] = useState(false);
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const [nickname, setNickname] = useState(false);

  const update = (patch: Partial<ListState>) =>
    setSp(new URLSearchParams(listSearch({ ...state, ...patch })), { replace: true });

  const visible = useMemo(() => (data ? data.items.filter((c) => matches(c, state)) : []), [data, state]);
  const groups = useMemo(() => groupCards(visible, state.group, data?.themes), [visible, state.group, data?.themes]);
  const { collapsed, toggle: toggleGroup, collapseAll, expandAll } = useCollapsed(studyId, state.group);
  // 按主题分组时展开的相似卡、展开的"其余要点"（PLAN §7.3 v4.8），和分组收起一样记在本标签页里
  const openPoints = useCollapsed(studyId, "theme:points");
  const openMore = useCollapsed(studyId, "theme:more");
  const visiblePoints = data?.visible_points ?? 10;
  const grouped = state.group !== "none";
  const pickedIds = [...picked];
  const pickedEvidence = data?.items.filter((c) => picked.has(c.id) && c.relation === "补证据").length ?? 0;

  function face(c: Card, key: string, fold?: ReactNode) {
    return (
      <CardFace
        key={key}
        card={c}
        studyId={studyId}
        selectable={selecting}
        selected={picked.has(c.id)}
        onToggle={() => toggle(c.id)}
        fold={fold}
      />
    );
  }

  /** 按主题分组：每个要点只露出代表卡，相似的场景版本折叠；主题内只露出前几个要点，其余折叠。 */
  function renderPoints(themeKey: string, points: PointGroup[]) {
    const showAll = openMore.collapsed.has(themeKey);
    const shown = showAll ? points : points.slice(0, visiblePoints);
    const hidden = points.slice(visiblePoints);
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
          {showAll ? "收起其余要点" : `其余 ${hidden.length} 个要点 · ${cards} 张卡`}
        </button>,
      );
    }
    return out;
  }

  function toggle(id: number) {
    setPicked((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  return (
    <main className="page wide">
      <div className="section-head">
        <div>
          <p className="meta">
            <Link to={`/studies/${studyId}`}>← 研究进度</Link>
          </p>
          <h1>场景卡{data ? ` · ${data.total} 张` : ""}</h1>
          {data && <p className="lead">研究 {data.study.short_id}</p>}
          <StudyTabs studyId={studyId} cardCount={data?.total} />
        </div>
        {data && data.total > 0 && (
          <button className={selecting ? "" : "secondary"} onClick={() => setSelecting(!selecting)}>
            <Download size={14} aria-hidden="true" /> {selecting ? "完成勾选" : "勾选导出"}
          </button>
        )}
      </div>

      {isLoading && <p className="hint">加载中…</p>}
      {error && <div className="error-box">{(error as Error).message}</div>}
      {data && data.total === 0 && (
        <p className="hint">这个研究还没有场景卡。写卡在抓取和抽取都结束后进行，可以回研究进度页看进展。</p>
      )}

      {data && data.total > 0 && (
        <>
          <CoveragePanel coverage={data.coverage} notes={data.notes} />

          <div className="toolbar">
            {state.theme && (
              <div className="chip-row">
                <span className="chip-label">主题</span>
                <button className="chip on" onClick={() => update({ theme: null })} aria-label={`取消只看主题 ${state.theme}`}>
                  {state.theme} <X size={12} aria-hidden="true" />
                </button>
              </div>
            )}
            <div className="chip-row" role="group" aria-label="类型">
              <span className="chip-label">类型</span>
              <button className={`chip${state.polarity ? "" : " on"}`} onClick={() => update({ polarity: null })}>全部</button>
              {TYPES.map((t) => (
                <button key={t} className={`chip${state.polarity === t ? " on" : ""}`} onClick={() => update({ polarity: t })}>
                  {t}
                </button>
              ))}
            </div>
            <div className="chip-row" role="group" aria-label="与场景库关系">
              <span className="chip-label">与场景库</span>
              <button className={`chip${state.relation ? "" : " on"}`} onClick={() => update({ relation: null })}>全部</button>
              {RELATIONS.map((r) => (
                <button key={r} className={`chip${state.relation === r ? " on" : ""}`} onClick={() => update({ relation: r })}>
                  {r}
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
                  <button className="chip" onClick={() => collapseAll(groups.map((g) => g.key))}>全部收起</button>
                  <button className="chip" onClick={expandAll} disabled={!collapsed.size}>全部展开</button>
                </span>
              )}
            </div>
          </div>

          {selecting && (
            <div className="export-bar">
              <span>已选 <b>{picked.size}</b> 张</span>
              <button className="secondary" onClick={() => setPicked(new Set(visible.map((c) => c.id)))}>全选当前 {visible.length} 张</button>
              <button className="secondary" onClick={() => setPicked(new Set())} disabled={!picked.size}>清空</button>
              <label className="check">
                <input type="checkbox" checked={nickname} onChange={(e) => setNickname(e.target.checked)} />
                包含车主昵称（场景库网页是公开的，勾选即公开）
              </label>
              <span className="spacer" />
              {picked.size > 0 ? (
                <>
                  <a className="button" href={exportUrl(studyId, "xlsx", pickedIds, nickname)}>导出 XLSX</a>
                  <a className="button secondary" href={exportUrl(studyId, "csv", pickedIds, nickname)}>CSV</a>
                  <a className="button secondary" href={exportUrl(studyId, "json", pickedIds, nickname)}>stories.json</a>
                  {pickedEvidence > 0 && (
                    <a className="button secondary" href={exportUrl(studyId, "csv", pickedIds, nickname, "append")}>
                      追加证据清单 CSV（{pickedEvidence}）
                    </a>
                  )}
                </>
              ) : (
                <span className="meta">先勾选要导出的卡</span>
              )}
            </div>
          )}
          {selecting && (
            <p className="meta export-note">
              补证据卡不作为新卡导出：XLSX 里在"追加证据清单"工作表，CSV 另有一个清单文件，stories.json 里不含。
            </p>
          )}

          {visible.length === 0 && <p className="hint">当前筛选下没有卡片。</p>}
          {groups.map((g) => {
            const closed = grouped && collapsed.has(g.key);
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
                      onClick={() => toggleGroup(g.key)}
                    >
                      <ChevronDown size={16} className="group-caret" aria-hidden="true" />
                      <span className="group-name">{g.title}</span> <span className="meta">{g.subtitle}</span>
                    </button>
                  </h2>
                )}
                {!closed && (
                  <div className="card-grid" id={bodyId}>
                    {g.points
                      ? renderPoints(g.key, g.points)
                      : g.cards.map((c) => face(c, `${g.key}-${c.id}`))}
                  </div>
                )}
              </section>
            );
          })}
        </>
      )}
    </main>
  );
}
