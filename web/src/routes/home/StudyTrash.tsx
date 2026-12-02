import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type KeyboardEvent } from "react";
import { Link } from "react-router";
import { errorText } from "../../api/client";
import { deletePreview, refreshAfterTrash, restoreStudies, useDeletedStudies } from "../../api/queries";
import type { DeletePreviewItem, StudyBrief } from "../../api/types";
import { studyTitle } from "../../lib/library";
import { fullTime, relativeTime } from "../../lib/time";

/** 列表里最多列几项，多了写「等 N 项」 */
const LIST_MAX = 8;

function line(s: StudyBrief): string {
  const range = s.review_years ? `近 ${s.review_years} 年` : "全部口碑";
  const result = s.status === "pending" || s.status === "running"
    ? "进行中"
    : s.status === "failed" && !s.card_count ? "出错" : `${s.card_count} ${s.pipeline === "ideas" ? "条 idea" : "张场景卡"}`;
  return `${studyTitle(s.series)} · ${range} · ${relativeTime(s.created_at)} · ${result}`;
}

/**
 * 删除确认框（PLAN v4.18）：列出要删的研究；有入库候选标记的、还在研究的单独提醒；
 * 默认停在「取消」上（按回车不会误删），点红色按钮才删。
 */
export function DeleteDialog({
  ids,
  restoreDays,
  busy,
  onCancel,
  onConfirm,
}: {
  ids: number[];
  restoreDays: number;
  busy: boolean;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  const [items, setItems] = useState<DeletePreviewItem[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    deletePreview(ids).then((r) => setItems(r.items)).catch((e) => setError(errorText(e)));
  }, [ids]);
  const n = ids.length;
  const marked = (items ?? []).filter((s) => s.marks > 0);
  const active = (items ?? []).filter((s) => s.active);

  function onKey(event: KeyboardEvent) {
    event.stopPropagation();
    if (event.key === "Escape") onCancel();
  }

  return (
    <div className="mark-overlay" onMouseDown={(e) => e.target === e.currentTarget && !busy && onCancel()} onKeyDown={onKey}>
      <div className="mark-dialog delete-dialog" role="alertdialog" aria-modal="true" aria-labelledby="delete-title">
        <h2 id="delete-title">删除 {n} 项研究？</h2>
        {error && <div className="error-box">{error}</div>}
        {!items && !error && <p className="meta">加载中…</p>}
        {items && (
          <ul className="delete-list">
            {items.slice(0, LIST_MAX).map((s) => (
              <li key={s.id}><span>{line(s)}</span><span className="meta">{s.short_id}</span></li>
            ))}
            {items.length > LIST_MAX && <li className="meta">等 {items.length} 项</li>}
          </ul>
        )}
        {marked.map((s) => (
          <p key={`m${s.id}`} className="delete-warn">
            ⚠ {studyTitle(s.series)}（{s.short_id}）有 {s.marks} 条入库候选标记
            {s.unexported > 0 ? `，其中 ${s.unexported} 条还没导出过` : ""}，删除后入库候选里也看不到它们。需要的话先去
            <Link to={`/candidates?study=${s.id}`} onClick={onCancel}>入库候选</Link>导出。
          </p>
        ))}
        {active.map((s) => (
          <p key={`a${s.id}`} className="delete-warn">
            ⚠ {studyTitle(s.series)}（{s.short_id}）还在研究，删除后会停下，恢复后也不能接着做，要重新发起。
          </p>
        ))}
        <p>
          删除后放在研究库最下面的「最近删除」里，{restoreDays} 天内谁都可以恢复；{restoreDays} 天后自动彻底删除，找不回来。
        </p>
        <div className="mark-dialog-actions">
          <button type="button" className="secondary" onClick={onCancel} disabled={busy} autoFocus>取消</button>
          <button type="button" className="danger-solid" onClick={onConfirm} disabled={busy || !items}>
            {busy ? "删除中…" : `删除 ${n} 项`}
          </button>
        </div>
      </div>
    </div>
  );
}

function leftText(purgeAt: string | null): string {
  if (!purgeAt) return "";
  const hours = Math.max(0, (new Date(purgeAt).getTime() - Date.now()) / 3_600_000);
  if (hours < 1) return "马上彻底删除";
  if (hours < 24) return `${Math.ceil(hours)} 小时后彻底删除`;
  return `${Math.ceil(hours / 24)} 天后彻底删除`;
}

/** 最近删除（PLAN v4.18）：研究库最下面，平时收起；谁都能恢复，3 天后自动彻底删除。 */
export function RecentlyDeleted({ onRestored }: { onRestored: (n: number) => void }) {
  const { data } = useDeletedStudies();
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const items = data?.items ?? [];
  if (items.length === 0) return null;

  async function restore(id: number) {
    setBusy(id);
    setError(null);
    try {
      const r = await restoreStudies([id]);
      if (!r.restored.length) setError("没能恢复：已经过了 3 天，正在彻底删除");
      else onRestored(r.restored.length);
      refreshAfterTrash(queryClient);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(null);
    }
  }

  return (
    <section className="trash" aria-label="最近删除">
      <button type="button" className="trash-toggle" aria-expanded={open} onClick={() => setOpen(!open)}>
        最近删除 · {items.length} 项 {open ? "▴" : "▸"}
      </button>
      {open && (
        <>
          <p className="meta">{data?.restore_days ?? 3} 天内谁都可以恢复，恢复后结果、标记都和删除前一样；到期自动彻底删除。</p>
          {error && <div className="error-box">{error}</div>}
          <ul className="trash-list">
            {items.map((s) => (
              <li key={s.id}>
                <span className="trash-title">{line(s)} <span className="meta">{s.short_id}</span></span>
                <span className="meta" title={s.deleted_at ? fullTime(s.deleted_at) : undefined}>
                  {s.deleted_by || "未署名"} {s.deleted_at ? relativeTime(s.deleted_at) : ""} 删除 · {leftText(s.purge_at)}
                </span>
                <button type="button" className="secondary" disabled={busy !== null} onClick={() => void restore(s.id)}>
                  {busy === s.id ? "恢复中…" : "恢复"}
                </button>
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}
