import { useQueryClient } from "@tanstack/react-query";
import { useWindowVirtualizer } from "@tanstack/react-virtual";
import { ArrowDown, ArrowUp, Download } from "lucide-react";
import { memo, useEffect, useLayoutEffect, useMemo, useRef, useState, type MouseEvent } from "react";
import { Link, useLocation, useSearchParams } from "react-router";
import { download, errorText } from "../../api/client";
import { useCandidates } from "../../api/queries";
import type { CandidateItem, Facet } from "../../api/types";
import IdeaDrawer from "../../components/idea/IdeaDrawer";
import { useIdeaDrawer } from "../../components/idea/useIdeaDrawer";
import { useMarkActions } from "../../components/marks/MarkProvider";
import { keepDrawer } from "../../lib/drawer";
import { markTime } from "../../lib/operator";
import {
  DEFAULT_CANDIDATES, DEFAULT_DETAIL, candidateSearch, detailSearch, parseCandidates,
  type CandidateSort, type CandidateState,
} from "../../lib/urlState";

/** 行高固定（和 marks.css 的 .cand-slot .cand-row 一致），虚拟滚动才稳 */
const ROW = 112;
/** 点进详情前记下滚到哪了，「返回」后回到原处 */
const SCROLL_KEY = "r2s.candidates.scroll";
const DESC_FIRST: CandidateSort[] = ["marked", "reviews"];

function Select({ label, value, options, all, onChange }: {
  label: string; value: string; options: Facet[]; all: string; onChange: (value: string) => void;
}) {
  // 网址里带着的值不在选项里（比如那一项现在是 0 张）：照样列出来，不然下拉框显示成「全部」
  const missing = value !== "" && !options.some((o) => String(o.value) === value);
  return (
    <label>
      {label}
      <select value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">{all}</option>
        {missing && <option value={value}>{value}</option>}
        {options.map((o) => (
          <option key={String(o.value)} value={String(o.value)}>{o.label}（{o.count}）</option>
        ))}
      </select>
    </label>
  );
}

const Row = memo(function Row({ item, picked, from, onPick, onUnmark, onAck, onOpen, onIdea }: {
  item: CandidateItem;
  picked: boolean;
  from: string;
  onPick: (id: number) => void;
  onUnmark: (id: number) => void;
  onAck: (id: number) => void;
  onOpen: () => void;
  /** 座舱 idea（v4.16）：在这一页的右侧抽屉里打开，evidence 是直接看口碑原文 */
  onIdea: (no: string, evidence: boolean) => void;
}) {
  const alive = item.card_id !== null;
  const isIdea = item.kind === "idea";
  const detail = `/studies/${item.study.id}/cards/${encodeURIComponent(item.no)}`;
  const back = { from };
  const ideaClick = (evidence: boolean) => (e: MouseEvent) => {
    if (e.metaKey || e.ctrlKey || e.shiftKey || e.button !== 0) return;
    e.preventDefault();
    onIdea(item.no, evidence);
  };
  const names = item.vehicles;
  return (
    <div className={`cand-row${alive ? "" : " gone"}`}>
      <input
        type="checkbox"
        checked={picked}
        onChange={() => onPick(item.id)}
        aria-label={`选择 ${item.no} ${item.title}`}
      />
      <div className="cand-title">
        <span className="cand-no">
          {item.polarity && item.direction && (
            <span className={`polarity ${item.direction === "正向" ? "pos" : "neg"}`}>
              <span className="polarity-dot" aria-hidden="true" />
              {item.polarity}
            </span>
          )}
          {item.no}
        </span>
        {alive && isIdea ? (
          <Link to={detail} onClick={ideaClick(false)} title={item.title}>{item.title}</Link>
        ) : alive ? (
          <Link to={detail} state={back} onClick={onOpen} title={item.title}>{item.title}</Link>
        ) : (
          <span className="cand-gone-title" title={item.title}>{item.title}</span>
        )}
        {item.state === "gone" && <span className="cand-flag gone">原卡不在了</span>}
        {item.state === "pending" && <span className="cand-flag pending">研究重算中</span>}
        {item.state === "changed" && (
          <span
            className={`cand-flag ${item.change === "renumbered" ? "changed" : "note"}`}
            title={item.change === "renumbered" ? `研究重算过，编号由 ${item.change_from} 变为 ${item.no}` : undefined}
          >
            {item.change === "renumbered"
              ? `研究重算过，编号由 ${item.change_from} 变为 ${item.no}`
              : "研究重算过，内容可能有调整"}
            <button type="button" className="link-button" onClick={() => onAck(item.id)}>知道了</button>
          </span>
        )}
      </div>
      <div className="cand-clip" title={item.scene}>{item.scene || "—"}</div>
      <div>
        <div className="cand-one" title={item.theme ?? ""}>{item.theme || "—"}</div>
        {item.need && <div className="cand-sub" title={item.need}>{item.need}</div>}
      </div>
      <div>
        <div className="cand-clip story" title={item.story_preview}>{item.story_preview || "—"}</div>
        {item.point && <div className="cand-sub" title={item.point}>要点：{item.point}</div>}
      </div>
      <div title={names.map((v) => (v.reviews === null ? v.name : `${v.name} × ${v.reviews}`)).join("、")}>
        {names.slice(0, 2).map((v) => (
          <div className="cand-one" key={v.series_id}>
            {v.name}{v.reviews !== null && ` × ${v.reviews}`}
          </div>
        ))}
        {names.length > 2 && <div className="cand-sub">等 {names.length} 款</div>}
      </div>
      <div>
        {item.review_count === null ? "—" : `${item.review_count} 条`}
        {item.owner_count !== null && <div className="cand-sub">（{item.owner_count} 位车主）</div>}
      </div>
      <div>
        <Link to={`/studies/${item.study.id}/${isIdea ? "ideas" : "cards"}`} title="打开这个研究">{item.study.short_id}</Link>
      </div>
      <div>
        <div className="cand-one" title={item.marker.label}>{item.marker.label}</div>
        <div className="cand-sub">{markTime(item.marked_at)}</div>
        {item.exported_at && <div className="cand-sub" title={`上次导出：${markTime(item.exported_at)}`}>已导出过</div>}
      </div>
      <div className="cand-ops">
        {alive && (
          <Link
            to={detail + detailSearch({ ...DEFAULT_DETAIL, tab: "evidence" })}
            state={isIdea ? undefined : back}
            onClick={isIdea ? ideaClick(true) : onOpen}
          >
            原文
          </Link>
        )}
        <button type="button" className="link-button" onClick={() => onUnmark(item.id)}>取消标记</button>
      </div>
    </div>
  );
});

/**
 * 入库候选（PLAN §7.9 v4.12）：所有研究里被标记的卡汇总在一张表里，不按研究分开。
 * 筛选、排序都写进网址、在服务器上做；每批 100 行，滚到底接着取，屏幕外的行不画。
 */
export default function CandidatesPage() {
  const [sp, setSp] = useSearchParams();
  const location = useLocation();
  const actions = useMarkActions();
  const queryClient = useQueryClient();
  const state = useMemo(() => parseCandidates(sp), [sp]);
  const search = candidateSearch(state);
  const { data, error, isLoading, hasNextPage, isFetchingNextPage, fetchNextPage } = useCandidates(search);
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const [nickname, setNickname] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [customTime, setCustomTime] = useState(false);

  const first = data?.pages[0];
  const items = useMemo(() => {
    // 取下一批的间隙有人标了新卡，两批之间可能重一行：按标记 id 去重
    const seen = new Set<number>();
    const out: CandidateItem[] = [];
    for (const page of data?.pages ?? []) {
      for (const item of page.items) {
        if (!seen.has(item.id)) {
          seen.add(item.id);
          out.push(item);
        }
      }
    }
    return out;
  }, [data]);

  const update = (patch: Partial<CandidateState>) => {
    setPicked(new Set());
    setSp((prev) => keepDrawer(prev, new URLSearchParams(candidateSearch({ ...state, ...patch }))), { replace: true });
  };
  const drawer = useIdeaDrawer();
  const { idea: openIdea, open: openDrawer, go: goDrawer } = drawer;
  const ideaSequence = useMemo(() => items.filter((i) => i.kind === "idea" && i.card_id !== null).map((i) => i.no), [items]);

  // 表格在页面里的起点：上面的筛选条、提醒条高度会变，每次画完量一下
  const bodyRef = useRef<HTMLDivElement>(null);
  const [margin, setMargin] = useState(0);
  useLayoutEffect(() => {
    const el = bodyRef.current;
    if (!el) return;
    const top = Math.round(el.getBoundingClientRect().top + window.scrollY);
    if (top !== margin) setMargin(top);
  });
  const virtualizer = useWindowVirtualizer({
    count: items.length,
    estimateSize: () => ROW,
    overscan: 8,
    scrollMargin: margin,
  });
  const rows = virtualizer.getVirtualItems();
  const lastIndex = rows.length ? rows[rows.length - 1].index : -1;

  useEffect(() => {
    if (hasNextPage && !isFetchingNextPage && lastIndex >= items.length - 10) void fetchNextPage();
  }, [hasNextPage, isFetchingNextPage, lastIndex, items.length, fetchNextPage]);

  // 从详情页「返回」：回到点进去之前滚到的位置
  const restored = useRef(false);
  useEffect(() => {
    if (restored.current || items.length === 0) return;
    restored.current = true;
    try {
      const saved = JSON.parse(sessionStorage.getItem(SCROLL_KEY) ?? "null") as { search: string; y: number } | null;
      sessionStorage.removeItem(SCROLL_KEY);
      if (saved && saved.search === search && saved.y > 0) requestAnimationFrame(() => window.scrollTo(0, saved.y));
    } catch {
      // 存不了、读不了就不恢复
    }
  }, [items.length, search]);

  const from = location.pathname + location.search;
  const handlers = useMemo(
    () => ({
      pick: (id: number) =>
        setPicked((prev) => {
          const next = new Set(prev);
          if (next.has(id)) next.delete(id);
          else next.add(id);
          return next;
        }),
      unmark: (id: number) => {
        setPicked((prev) => {
          if (!prev.has(id)) return prev;
          const next = new Set(prev);
          next.delete(id);
          return next;
        });
        void actions.unmark({ markIds: [id] });
      },
      ack: (id: number) => void actions.ack([id]),
      idea: (no: string, evidence: boolean) => {
        const detail = evidence ? { ...DEFAULT_DETAIL, tab: "evidence" as const } : undefined;
        if (openIdea) goDrawer(no, detail);
        else openDrawer(no, detail);
      },
      open: () => {
        try {
          sessionStorage.setItem(SCROLL_KEY, JSON.stringify({ search, y: window.scrollY }));
        } catch {
          // 存不了就算了
        }
      },
    }),
    [actions, search, openIdea, openDrawer, goDrawer],
  );

  const pickedItems = items.filter((i) => picked.has(i.id));
  const pickedSkipped = pickedItems.filter((i) => i.card_id === null).length;
  const exportCount = picked.size ? pickedItems.length - pickedSkipped : first?.exportable ?? 0;
  const skipped = picked.size ? pickedSkipped : first?.skipped ?? 0;
  const allPicked = items.length > 0 && items.every((i) => picked.has(i.id));
  const filtered = search.replace(/[?&]?(sort|dir)=[^&]*/g, "") !== "";

  async function exportXlsx() {
    if (exporting || exportCount === 0) return;
    if (skipped > 0 && !window.confirm(
      `${picked.size ? "勾选的卡里" : "当前筛选里"}有 ${skipped} 张原卡不在了或研究正在重算，这些不会导出（文件的「导出说明」里会列出来）。\n继续导出其余 ${exportCount} 张？`,
    )) return;
    setExporting(true);
    try {
      const { fresh, ...rest } = state;
      const name = await download("/api/marks/export", {
        filters: { ...rest, new: fresh },
        mark_ids: picked.size ? [...picked] : undefined,
        nickname,
      });
      actions.notify(`已导出 ${exportCount} 张：${name}`);
      void queryClient.invalidateQueries({ queryKey: ["marks"] });
    } catch (e) {
      actions.notify(errorText(e), "error");
    } finally {
      setExporting(false);
    }
  }

  async function unmarkPicked() {
    const ids = [...picked];
    setPicked(new Set());
    await actions.unmark({ markIds: ids });
  }

  function sortBy(sort: CandidateSort) {
    if (state.sort !== sort) return update({ sort, dir: null });
    const usual = DESC_FIRST.includes(sort);
    const desc = !(first?.desc ?? usual);
    update({ dir: desc === usual ? null : desc ? "desc" : "asc" });
  }

  function head(sort: CandidateSort, label: string) {
    const on = state.sort === sort;
    const desc = first?.desc ?? DESC_FIRST.includes(sort);
    return (
      <button
        type="button"
        className={`cand-sort${on ? " on" : ""}`}
        onClick={() => sortBy(sort)}
        title={on ? "点一下换方向" : `按${label}排序`}
      >
        {label}
        {on && (desc ? <ArrowDown size={12} aria-label="从大到小" /> : <ArrowUp size={12} aria-label="从小到大" />)}
      </button>
    );
  }

  const facets = first?.facets;
  const custom = customTime || Boolean(state.since || state.until);
  const stateOptions: Facet[] = facets
    ? [
        ...(first.attention > 0 || state.state === "attention"
          ? [{ value: "attention", label: "需要看一下的", count: first.attention }]
          : []),
        ...facets.state,
      ]
    : [];

  return (
    <main className="page wide">
      <div className="section-head">
        <div>
          <h1>
            入库候选{first ? ` · ${first.total} 张` : ""}
          </h1>
          <p className="lead">
            所有研究里标记过的 idea 和场景卡都在这里{first && first.total !== first.all ? `，当前筛选出 ${first.total} 张，一共 ${first.all} 张` : ""}。
            导出的表格按场景库的列排好，每条带两三条车主原话，供改写时对照。点 idea 的标题在右边打开详情。
          </p>
        </div>
        <div className="cand-head-actions">
          <button type="button" className="cand-name" onClick={actions.editName} title="改一下标记时署的名字">
            我的称呼：{actions.label}
          </button>
          <label className="check" title="场景库网页是公开的，勾选即公开">
            <input type="checkbox" checked={nickname} onChange={(e) => setNickname(e.target.checked)} />
            包含车主昵称
          </label>
          <button type="button" onClick={() => void exportXlsx()} disabled={exporting || exportCount === 0}>
            <Download size={14} aria-hidden="true" /> {exporting ? "正在导出…" : `导出 XLSX（${exportCount} 张）`}
          </button>
        </div>
      </div>

      {error && <div className="error-box">{errorText(error)}</div>}
      {first && first.attention > 0 && state.state !== "attention" && (
        <p className="mark-alert">
          有 {first.attention} 张标记需要看一下（研究重算后有变化，或原卡不在了）。
          <button
            type="button"
            className="link-button"
            onClick={() => update({ ...DEFAULT_CANDIDATES, state: "attention" })}
          >
            只看这 {first.attention} 张 →
          </button>
        </p>
      )}

      {facets && first.all > 0 && (
        <div className="cand-filters">
          <Select label="来源车型" all="全部" value={state.veh === null ? "" : String(state.veh)} options={facets.veh}
            onChange={(v) => update({ veh: v ? Number(v) : null })} />
          <Select label="研究" all="全部" value={state.study === null ? "" : String(state.study)} options={facets.study}
            onChange={(v) => update({ study: v ? Number(v) : null })} />
          <Select label="用车场景" all="全部" value={state.scene ?? ""} options={facets.scene}
            onChange={(v) => update({ scene: v || null })} />
          <Select label="与场景库" all="全部" value={state.rel ?? ""} options={facets.rel}
            onChange={(v) => update({ rel: v || null })} />
          <label>
            标记时间
            <select
              value={custom ? "custom" : state.t ?? ""}
              onChange={(e) => {
                const v = e.target.value;
                setCustomTime(v === "custom");
                if (v !== "custom") update({ t: v || null, since: null, until: null });
              }}
            >
              <option value="">全部</option>
              {facets.time.map((o) => (
                <option key={String(o.value)} value={String(o.value)}>{o.label}（{o.count}）</option>
              ))}
              <option value="custom">自选起止日期</option>
            </select>
          </label>
          {custom && (
            <>
              <label>
                从
                <input type="date" value={state.since ?? ""} max={state.until ?? undefined}
                  onChange={(e) => update({ since: e.target.value || null, t: null })} />
              </label>
              <label>
                到
                <input type="date" value={state.until ?? ""} min={state.since ?? undefined}
                  onChange={(e) => update({ until: e.target.value || null, t: null })} />
              </label>
            </>
          )}
          <Select label="标记人" all="全部" value={state.by ?? ""} options={facets.by}
            onChange={(v) => update({ by: v || null })} />
          <Select label="状态" all="全部" value={state.state ?? ""} options={stateOptions}
            onChange={(v) => update({ state: v || null })} />
          <label>
            <input type="checkbox" checked={state.fresh} onChange={(e) => update({ fresh: e.target.checked })} />
            只看还没导出过的（{facets.new}）
          </label>
          {filtered && (
            <button
              type="button"
              className="link-button"
              onClick={() => {
                setCustomTime(false);
                update({ ...DEFAULT_CANDIDATES, sort: state.sort, dir: state.dir });
              }}
            >
              清空筛选
            </button>
          )}
        </div>
      )}

      {isLoading && <p className="hint">加载中…</p>}
      {first && first.all === 0 && (
        <p className="hint">
          还没有标记。在 Idea 页（或场景卡列表）点右边的书签，标记过的就会汇总到这里。
        </p>
      )}
      {first && first.all > 0 && first.total === 0 && <p className="hint">当前筛选下没有标记的卡。</p>}

      {picked.size > 0 && (
        <div className="cand-bar">
          <span>已选 <b>{picked.size}</b> 张</span>
          <button type="button" className="secondary" onClick={() => void unmarkPicked()}>取消这 {picked.size} 张的标记</button>
          <button type="button" className="secondary" onClick={() => setPicked(new Set())}>清空勾选</button>
          <span className="meta">右上角的导出只导勾选的这几张</span>
        </div>
      )}

      {items.length > 0 && (
        <div className="cand-table">
          <div className="cand-row head">
            <input
              type="checkbox"
              checked={allPicked}
              onChange={() => setPicked(allPicked ? new Set() : new Set(items.map((i) => i.id)))}
              aria-label={`全选已加载的 ${items.length} 张`}
              title={`全选已加载的 ${items.length} 张`}
            />
            <span>标题</span>
            {head("scene", "用车场景")}
            <span>需求主题</span>
            <span>用户故事 / 要点</span>
            {head("vehicle", "来源车型")}
            {head("reviews", "口碑")}
            {head("study", "研究")}
            {head("marked", "标记")}
            <span>操作</span>
          </div>
          <div className="cand-body" ref={bodyRef} style={{ height: virtualizer.getTotalSize() }}>
            {rows.map((v) => {
              const item = items[v.index];
              return (
                <div
                  className="cand-slot"
                  key={item.id}
                  style={{ transform: `translateY(${v.start - virtualizer.options.scrollMargin}px)` }}
                >
                  <Row
                    item={item}
                    picked={picked.has(item.id)}
                    from={from}
                    onPick={handlers.pick}
                    onUnmark={handlers.unmark}
                    onAck={handlers.ack}
                    onOpen={handlers.open}
                    onIdea={handlers.idea}
                  />
                </div>
              );
            })}
          </div>
          {isFetchingNextPage && <p className="hint cand-more">正在取下一批…</p>}
          {!hasNextPage && items.length > 30 && <p className="meta cand-more">共 {items.length} 张，到底了</p>}
        </div>
      )}
      {drawer.idea && (
        <IdeaDrawer
          cardNo={drawer.idea}
          sequence={ideaSequence}
          detail={drawer.detail}
          onDetail={drawer.setDetail}
          onNavigate={drawer.go}
          onClose={drawer.close}
        />
      )}
    </main>
  );
}
