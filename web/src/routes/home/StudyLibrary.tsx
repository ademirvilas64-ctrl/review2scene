import { ChevronDown, Trash2, X } from "lucide-react";
import { useEffect, useState } from "react";
import { Link } from "react-router";
import { useQueryClient } from "@tanstack/react-query";
import { errorText } from "../../api/client";
import { deleteStudies, refreshAfterTrash, restoreStudies, useStudySearch } from "../../api/queries";
import type { StudySummary } from "../../api/types";
import { useDebounced } from "../../lib/debounce";
import { stackStudies, studyHome, studyTitle, type StudyStack } from "../../lib/library";
import { operatorCode, operatorName } from "../../lib/operator";
import { fullTime, relativeTime } from "../../lib/time";
import { DeleteDialog, RecentlyDeleted } from "./StudyTrash";

/** 一次最多合并查看几个研究（和 app/api/merged.py 的 MAX_STUDIES 一致） */
const MERGE_MAX = 20;

function sourceText(s: StudySummary): string {
  const parts = [];
  if (s.sources.includes("autohome")) parts.push(`汽车之家 ${s.reviews.autohome.toLocaleString("zh-CN")} 篇`);
  if (s.sources.includes("xiaohongshu")) parts.push(`小红书 ${s.reviews.xiaohongshu} 篇`);
  const range = s.review_years ? `近 ${s.review_years} 年` : "全部口碑";
  return `${parts.join(" + ")} · ${range}`;
}

/** 卡片第二行：研究用途；以前没有这一栏，大家把备注写在发起人里，就显示发起人那一栏。 */
function noteOf(s: StudySummary): { note: string | null; who: string | null } {
  if (s.purpose) return { note: s.purpose, who: s.initiator };
  return { note: s.initiator, who: null };
}

function Result({ s }: { s: StudySummary }) {
  if (s.status === "pending" || s.status === "running") {
    const st = s.stage;
    const pct = st && st.total ? Math.round((st.done / st.total) * 100) : 0;
    return (
      <div className="sc-result">
        <div className="sc-progress" aria-label={`进度 ${pct}%`}><span style={{ width: `${Math.max(pct, 3)}%` }} /></div>
        <p className="sc-stage">
          {st ? st.label : "排队中"}
          {st && st.total > 1 && <span className="meta"> {st.done} / {st.total}</span>}
        </p>
      </div>
    );
  }
  if (s.status === "failed") {
    return <div className="sc-result"><p className="fail sc-error">{s.error_summary || "研究出错了，点进去看原因"}</p></div>;
  }
  const ideas = s.pipeline === "ideas";
  return (
    <div className="sc-result">
      <p className="sc-count">
        <b>{s.card_count}</b> {ideas ? "条座舱 idea" : "张场景卡"}
      </p>
      {s.card_count > 0 && (
        <p className="sc-domains">
          {s.domains.map((d) => (
            <span key={d.domain} className={d.count ? "" : "zero"}>{d.domain} {d.count}</span>
          ))}
        </p>
      )}
      {s.top && (
        <p className="sc-top" title={s.top.title}>
          <span className="meta">车主说得最多：</span>{s.top.title}<span className="meta">（{s.top.owners} 位）</span>
        </p>
      )}
    </div>
  );
}

function StudyCard({
  stack,
  selecting,
  picked,
  onToggle,
}: {
  stack: StudyStack;
  selecting: boolean;
  picked: Set<number>;
  onToggle: (id: number) => void;
}) {
  const [open, setOpen] = useState(false);
  const s = stack.front;
  const { note, who } = noteOf(s);
  const active = s.status === "pending" || s.status === "running";
  const check = (x: StudySummary) =>
    selecting && (
      <input
        type="checkbox"
        className="sc-check"
        checked={picked.has(x.id)}
        onChange={() => onToggle(x.id)}
        aria-label={`勾选研究 ${x.short_id}`}
      />
    );
  return (
    <article className={`study-card${picked.has(s.id) ? " picked" : ""}${active ? " active" : ""}`}>
      <div className="sc-head">
        {check(s)}
        <h3 className="sc-title">
          <Link to={studyHome(s)} className="sc-link">{studyTitle(s.series)}</Link>
        </h3>
        {active && <span className="tag tag-blue">进行中</span>}
        {s.status === "failed" && <span className="tag sc-fail">出错</span>}
        {s.status === "done" && s.pipeline !== "ideas" && <span className="tag">旧版·场景卡</span>}
      </div>
      {note && <p className="sc-note" title={note}>{note}</p>}
      <Result s={s} />
      <p className="sc-source">{sourceText(s)}</p>
      <div className="sc-foot">
        <span title={`${s.short_id} · ${fullTime(s.created_at)}`}>
          {who ? `${who} · ` : ""}{relativeTime(s.created_at)}
        </span>
        {s.marked > 0 && <span>已标记 {s.marked}</span>}
        {stack.others.length > 0 && (
          <button type="button" className="sc-more" aria-expanded={open} onClick={() => setOpen(!open)}>
            另有 {stack.others.length} 次 <ChevronDown size={12} aria-hidden="true" className={open ? "flip" : ""} />
          </button>
        )}
      </div>
      {open && (
        <ul className="sc-others">
          {stack.others.map((o) => (
            <li key={o.id}>
              {check(o)}
              <Link to={studyHome(o)} title={fullTime(o.created_at)}>
                {relativeTime(o.created_at)} · {o.review_years ? `近 ${o.review_years} 年` : "全部口碑"}
                {o.sources.includes("xiaohongshu") ? " · 含小红书" : ""} ·{" "}
                {o.status === "failed" ? "出错" : `${o.card_count} ${o.pipeline === "ideas" ? "条 idea" : "张卡"}`}
              </Link>
              {(o.purpose || o.initiator) && <span className="meta"> {o.purpose || o.initiator}</span>}
            </li>
          ))}
        </ul>
      )}
    </article>
  );
}

/**
 * 首页下半部分：研究库（PLAN §10.3 v4.16）。一项研究一张卡片，整张可点；同一组车型做过多次的叠成一张。
 * 搜索词写进网址（q），「研究过 N 次」点过来的只看某款车（car）。
 */
export default function StudyLibrary({
  studies,
  loading,
  error,
  keyword,
  onKeyword,
  car,
  onClearCar,
  onStartWith,
}: {
  studies: StudySummary[];
  loading: boolean;
  error: string | null;
  keyword: string;
  onKeyword: (q: string) => void;
  car: { id: number; name: string } | null;
  onClearCar: () => void;
  onStartWith: (q: string) => void;
}) {
  const [draft, setDraft] = useState(keyword);
  const q = useDebounced(draft.trim(), 200);
  useEffect(() => {
    if (q !== keyword) onKeyword(q);
  }, [q, keyword, onKeyword]);
  useEffect(() => setDraft((d) => (d.trim() === keyword ? d : keyword)), [keyword]);
  const found = useStudySearch(keyword);
  const matched = keyword && found.data ? new Set(found.data.ids) : null;
  const shown = studies.filter((s) => (!matched || matched.has(s.id)) && (!car || s.series_ids.includes(car.id)));
  const stacks = stackStudies(shown);

  const [selecting, setSelecting] = useState(false);
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const chosen = studies.filter((s) => picked.has(s.id)).sort((a, b) => a.id - b.id);
  const results = chosen.reduce((n, s) => n + s.card_count, 0);
  // 合并查看要选中的都出了结果、至少两项；删除选一项就行（v4.18）
  const mergeBlock =
    chosen.length < 2 ? "再勾一个研究就可以合并查看"
      : chosen.length > MERGE_MAX ? `一次最多合并 ${MERGE_MAX} 个研究`
        : chosen.some((s) => s.card_count === 0) ? "选中的研究里有还没出结果的，不能合并查看"
          : null;
  const queryClient = useQueryClient();
  const [confirming, setConfirming] = useState<number[] | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [toast, setToast] = useState<{ text: string; undo?: number[]; tone?: "error" } | null>(null);
  const [restoreDays, setRestoreDays] = useState(3);
  useEffect(() => {
    if (!toast) return;
    const timer = window.setTimeout(() => setToast(null), toast.undo ? 10_000 : 6_000);
    return () => window.clearTimeout(timer);
  }, [toast]);

  async function confirmDelete() {
    if (!confirming) return;
    setDeleting(true);
    try {
      const r = await deleteStudies(confirming, operatorName(), operatorCode());
      setRestoreDays(r.restore_days);
      setPicked(new Set());
      setConfirming(null);
      setToast({ text: `已删除 ${r.deleted.length} 项研究，${r.restore_days} 天内可在「最近删除」里恢复`, undo: r.deleted });
    } catch (e) {
      setToast({ text: errorText(e), tone: "error" });
      setConfirming(null);
    } finally {
      setDeleting(false);
      refreshAfterTrash(queryClient);
    }
  }

  async function undo(ids: number[]) {
    setToast(null);
    try {
      await restoreStudies(ids);
    } catch (e) {
      setToast({ text: errorText(e), tone: "error" });
    } finally {
      refreshAfterTrash(queryClient);
    }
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
    <section className="library" id="library" aria-label="研究库">
      <div className="library-head">
        <h2>研究库 <span className="meta">{studies.length} 项</span></h2>
        {studies.length > 0 && (
          <div className="library-tools">
            <input
              type="search"
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              placeholder="搜车型、品牌、用途、发起人或编号"
              aria-label="搜索研究库"
            />
            <button
              type="button"
              className={selecting ? "" : "secondary"}
              onClick={() => {
                setSelecting(!selecting);
                setPicked(new Set());
              }}
            >
              {selecting ? "取消多选" : "多选"}
            </button>
          </div>
        )}
      </div>
      {(car || matched) && (
        <div className="chip-row library-filter">
          {car && (
            <button type="button" className="chip on" onClick={onClearCar} aria-label={`不再只看 ${car.name}`}>
              只看：{car.name} <X size={12} aria-hidden="true" />
            </button>
          )}
          <span className="meta">{shown.length} 项研究</span>
        </div>
      )}
      {selecting && <p className="meta">勾选研究后，在底部合并查看（两项以上做完的研究，结果放在一页里看）或删除。</p>}
      {loading && <p className="hint">加载中…</p>}
      {error && <div className="error-box">{error}</div>}
      {!loading && !error && studies.length === 0 && <p className="hint">还没有研究，在上面输入第一款车。</p>}
      {keyword && found.data && shown.length === 0 && (
        <div className="empty-search">
          <p>
            没有「{keyword}」的研究。
            <button type="button" className="link-button" onClick={() => onStartWith(keyword)}>在上面发起 ›</button>
          </p>
        </div>
      )}
      <div className="study-grid">
        {stacks.map((st) => (
          <StudyCard key={st.front.id} stack={st} selecting={selecting} picked={picked} onToggle={toggle} />
        ))}
      </div>
      <RecentlyDeleted onRestored={(n) => setToast({ text: `已恢复 ${n} 项研究` })} />
      {chosen.length > 0 && (
        <div className="merge-bar">
          <span>已选 <b>{chosen.length}</b> 项研究 · 共 <b>{results}</b> 条</span>
          <span className="spacer" />
          {mergeBlock ? (
            <button type="button" className="secondary" disabled title={mergeBlock}>合并查看</button>
          ) : (
            <Link className="button" to={`/cards?studies=${chosen.map((s) => s.id).join(",")}`}>合并查看</Link>
          )}
          <button type="button" className="danger" onClick={() => setConfirming(chosen.map((s) => s.id))}>
            <Trash2 size={13} aria-hidden="true" /> 删除
          </button>
          <button type="button" className="secondary" onClick={() => setPicked(new Set())}>清空勾选</button>
        </div>
      )}
      {confirming && (
        <DeleteDialog
          ids={confirming}
          restoreDays={restoreDays}
          busy={deleting}
          onCancel={() => setConfirming(null)}
          onConfirm={() => void confirmDelete()}
        />
      )}
      {toast && (
        <div className={`mark-toast${toast.tone === "error" ? " error" : ""}`} role="status">
          <span>{toast.text}</span>
          {toast.undo && (
            <button type="button" className="mark-toast-undo" onClick={() => void undo(toast.undo ?? [])}>撤销</button>
          )}
          <button type="button" className="mark-toast-close" aria-label="关闭提示" onClick={() => setToast(null)}>×</button>
        </div>
      )}
    </section>
  );
}
