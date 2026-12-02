import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type ReactNode } from "react";
import { Link, useLocation } from "react-router";
import { errorText } from "../../api/client";
import { refreshAfterTrash, restoreStudies, useStudyProgress } from "../../api/queries";
import type { StudyProgress } from "../../api/types";
import { studyTitle } from "../../lib/library";
import { fullTime, relativeTime } from "../../lib/time";
import StudyTabs from "../StudyTabs";

const TAB_LABELS: Record<string, string> = {
  ideas: "Idea", cards: "场景卡", themes: "主题总览", experiences: "车主体验",
};

function n(value: number): string {
  return value.toLocaleString("zh-CN");
}

/** 车主体验页签的条数：出 idea 的研究去掉了座舱以外的事，场景卡研究是全部体验。 */
export function experienceCount(p: StudyProgress): number | undefined {
  if (p.notes.voices) return p.notes.voices.experiences - p.notes.voices.out;
  return p.notes.theme_cell?.experiences;
}

function sourceText(p: StudyProgress): string {
  const parts = [];
  if (p.sources.includes("autohome")) parts.push(`汽车之家 ${n(p.reviews_fetched)} 篇口碑`);
  if (p.sources.includes("xiaohongshu") && p.xhs) parts.push(`小红书 ${p.xhs.kept} 篇笔记`);
  return parts.join(" + ");
}

/** 删掉的研究（v4.18）：照样能看，顶上写谁删的；3 天以内能直接恢复。 */
function DeletedBanner({ studyId, deleted }: { studyId: number; deleted: NonNullable<StudyProgress["deleted"]> }) {
  const queryClient = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function restore() {
    setBusy(true);
    setError(null);
    try {
      const r = await restoreStudies([studyId]);
      if (!r.restored.length) setError("没能恢复：已经过了 3 天，正在彻底删除");
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
      refreshAfterTrash(queryClient);
    }
  }
  return (
    <p className="study-banner deleted">
      这项研究已删除（{deleted.by || "未署名"}，{relativeTime(deleted.at)} 删除）。
      {deleted.restorable ? (
        <button type="button" className="link-button" disabled={busy} onClick={() => void restore()}>
          {busy ? "恢复中…" : "恢复"}
        </button>
      ) : (
        "已过 3 天，等待彻底删除。"
      )}
      {error && <span className="fail"> {error}</span>}
    </p>
  );
}

/**
 * 一项研究的页头（PLAN §7.11 v4.16）：标题是车型，编号放右上角小字；一行来源、范围、用途、日期；页签。
 * v4.17：「怎么来的」那一行搬进主题总览最上面的研究过程。
 * actions：页签右边的按钮（Idea 页的勾选导出等）。
 */
export default function StudyHeader({ studyId, actions }: { studyId: number; actions?: ReactNode }) {
  const { data: p, error } = useStudyProgress(studyId);
  const { pathname } = useLocation();
  const base = `/studies/${studyId}`;
  const tab = pathname.slice(base.length + 1).split("/")[0];
  const title = p ? studyTitle(p.series) : "";
  const ideas = p?.pipeline === "ideas";
  const active = p?.status === "pending" || p?.status === "running";

  useEffect(() => {
    if (title) document.title = `${title} · ${TAB_LABELS[tab] ?? "研究"} · 场景找一找`;
  }, [title, tab]);

  if (error) return <div className="error-box">{(error as Error).message}</div>;
  if (!p) return <div className="study-head"><p className="hint">加载中…</p></div>;
  const note = p.purpose ?? p.initiator;
  return (
    <header className="study-head">
      <div className="study-title-row">
        <h1>{title}</h1>
        <span className="study-no" title={fullTime(p.created_at)}>{p.short_id}</span>
      </div>
      <p className="study-meta">
        {active ? (
          <span className="tag tag-blue">进行中</span>
        ) : p.status === "failed" ? (
          <span className="tag sc-fail">出错</span>
        ) : (
          <b>{n(p.card_count)} {ideas ? "条座舱 idea" : "张场景卡"}</b>
        )}
        {sourceText(p) && <span>{sourceText(p)}</span>}
        <span>{p.review_range}</span>
        {note && <span title={p.purpose ? "研究用途" : "发起人"}>{note}</span>}
        {p.purpose && p.initiator && <span>{p.initiator}</span>}
        <span title={fullTime(p.created_at)}>{relativeTime(p.created_at)}</span>
      </p>
      {p.deleted && <DeletedBanner studyId={studyId} deleted={p.deleted} />}
      {active && tab !== "themes" && !p.deleted && (
        <p className="study-banner">
          还在研究，结果会陆续出来。<Link to={`${base}/themes`}>看进度 ›</Link>
        </p>
      )}
      <div className="study-tabs-row">
        <StudyTabs studyId={studyId} cardCount={p.card_count} ideas={ideas} experiences={experienceCount(p)} />
        {actions && <div className="head-actions">{actions}</div>}
      </div>
    </header>
  );
}
