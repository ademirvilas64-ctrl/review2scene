import { ArrowDown, ArrowUp, Copy, ExternalLink } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router";
import { useReview } from "../../api/queries";
import type { ReviewHit } from "../../api/types";
import { isTyping } from "../../lib/keys";
import { detailSearch, DEFAULT_DETAIL } from "../../lib/urlState";
import Highlighter, { type HlSpan } from "./Highlighter";

/**
 * 阅读器（PLAN §7.5 右栏）：按汽车之家原始分段展示，默认只显示命中的分段，可展开全文；
 * 命中句按节点角色高亮、起点带角标；上一处 / 下一处（N / P）在命中句之间跳；
 * "这条口碑还支撑"跳到其他卡并停在同一条口碑上；"汽车之家原文 ↗"跳回原帖。
 * 小红书笔记（v4.13）：标题、正文两段全文展示，写抓取时间；链接打不开时提示在 App 里搜标题，标题可一键复制。
 * 内容一律按纯文本渲染（Highlighter 只产出文本节点）。
 */
export default function ReviewReader({
  reviewId,
  cardNo,
  studyId,
  active,
}: {
  reviewId: number;
  cardNo: string;
  studyId: number;
  active: string | null;
}) {
  const { data, isLoading, error } = useReview(reviewId, cardNo);
  const [expanded, setExpanded] = useState(false);
  const [current, setCurrent] = useState(0);
  const [copied, setCopied] = useState(false);
  const bodyRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    setCurrent(0);
    setExpanded(false);
    setCopied(false);
  }, [reviewId, active]);

  // 可跳转的命中处：选了拆招节点时只在该节点的句子之间跳
  const targets: ReviewHit[] = useMemo(
    () => (data ? data.hits.filter((h) => !active || h.key === active) : []),
    [data, active],
  );
  const spansBySection = useMemo(() => {
    const map = new Map<number, HlSpan[]>();
    for (const h of data?.hits ?? []) {
      const index = targets.indexOf(h);
      const list = map.get(h.section) ?? [];
      list.push({
        // 也支持这一点的评价（座舱 idea，v4.15）按支持的样子上色
        start: h.start, end: h.end, key: h.key, role: h.role, kind: h.kind === "counter" ? "counter" : "support",
        label: h.kind === "counter" ? "反向" : h.label, hit: index >= 0 ? index : undefined,
      });
      map.set(h.section, list);
    }
    return map;
  }, [data, targets]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (isTyping(e)) return;
      if (e.key === "n" || e.key === "N") setCurrent((c) => Math.min(c + 1, Math.max(targets.length - 1, 0)));
      if (e.key === "p" || e.key === "P") setCurrent((c) => Math.max(c - 1, 0));
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [targets.length]);

  // 定位到当前这处命中。刚打开一条口碑（比如从「用户原声」跳过来，v4.14）时一下子跳过去：平滑滚动在页签切换的
  // 同时开始会被打断、停在原地；N / P 在命中之间跳时才平滑滚动。
  const positioned = useRef<number | null>(null);
  useEffect(() => {
    const el = bodyRef.current?.querySelector(`[data-hit="${current}"]`);
    if (!el) return;
    const first = positioned.current !== reviewId;
    positioned.current = reviewId;
    el.scrollIntoView({ block: "center", behavior: first ? "auto" : "smooth" });
  }, [current, data, expanded, reviewId]);

  if (isLoading) return <p className="hint">正在打开原文…</p>;
  if (error || !data) return <div className="error-box">{error ? (error as Error).message : "没有找到这条口碑"}</div>;

  const xhs = data.platform_key === "xiaohongshu";
  const hitSections = new Set(data.hits.map((h) => h.section));
  const shown = expanded || xhs ? data.sections : data.sections.filter((s) => hitSections.has(s.seq));
  const hidden = data.sections.length - shown.length;

  async function copyTitle() {
    try {
      await navigator.clipboard.writeText(data?.title ?? "");
      setCopied(true);
    } catch {
      setCopied(false);
    }
  }

  return (
    <article className="reader">
      <header className="reader-head">
        <div>
          <span className={`tag platform-tag platform-${data.platform_key}`}>{data.platform}</span>{" "}
          <b>{data.vehicle}</b> · {data.spec || (xhs ? "款型不详" : "")}
        </div>
        <div className="meta">
          {data.date ?? "日期不详"} · {data.nickname}
          {xhs && data.fetched_at ? ` · 抓取于 ${new Date(data.fetched_at).toLocaleString("zh-CN", { hour12: false })}` : ""}
          {data.is_auth ? " · 认证车主" : ""}
          {data.distance ? ` · 行驶 ${data.distance}` : ""} · 本卡命中 {data.hits.length} 处
        </div>
        {data.purposes?.length > 0 && (
          <div className="meta" title="车主在汽车之家勾选的购车用途，场景判定时作辅助线索">
            车主勾选的购车用途：{data.purposes.join("、")}
          </div>
        )}
        <div className="reader-nav">
          <button className="secondary" onClick={() => setCurrent((c) => Math.max(c - 1, 0))} disabled={current <= 0}>
            <ArrowUp size={13} aria-hidden="true" /> 上一处
          </button>
          <span className="meta">
            {targets.length ? current + 1 : 0}/{targets.length}
          </span>
          <button
            className="secondary"
            onClick={() => setCurrent((c) => Math.min(c + 1, targets.length - 1))}
            disabled={current >= targets.length - 1}
          >
            <ArrowDown size={13} aria-hidden="true" /> 下一处
          </button>
          <span className="spacer" />
          {data.url && (
            <a href={data.url} target="_blank" rel="noopener noreferrer">
              {data.platform}原文 <ExternalLink size={12} aria-hidden="true" />
            </a>
          )}
        </div>
        {xhs && (
          <div className="meta">
            链接打不开时，可以在小红书 App 里搜标题找到这篇笔记；下面是抓取时的原文。
            {data.title && (
              <button type="button" className="secondary reader-copy" onClick={copyTitle}>
                <Copy size={12} aria-hidden="true" /> {copied ? "已复制标题" : "复制标题"}
              </button>
            )}
          </div>
        )}
        {data.also_supports.length > 0 && (
          <div className="reader-also">
            这条口碑还支撑：
            {data.also_supports.map((c) => (
              <Link
                key={c.no}
                to={`/studies/${studyId}/cards/${encodeURIComponent(c.no)}${detailSearch({ ...DEFAULT_DETAIL, tab: "evidence", review: reviewId })}`}
              >
                {c.short} {c.title}
              </Link>
            ))}
          </div>
        )}
      </header>
      <div className="reader-body" ref={bodyRef}>
        {shown.map((s) => (
          <section key={s.seq} className="reader-section">
            <h4>
              {s.name}
              {s.score ? ` · ${s.score} 分` : ""}
              {s.note && <span className="meta"> {s.note}</span>}
            </h4>
            <p className="reader-text">
              <Highlighter text={s.text} spans={spansBySection.get(s.seq) ?? []} active={active} current={current} />
            </p>
          </section>
        ))}
        {hidden > 0 && (
          <button className="secondary" onClick={() => setExpanded(true)}>
            展开全文（另有 {hidden} 段）
          </button>
        )}
        {expanded && data.sections.length > hitSections.size && (
          <button className="secondary" onClick={() => setExpanded(false)}>只看命中的分段</button>
        )}
      </div>
    </article>
  );
}
