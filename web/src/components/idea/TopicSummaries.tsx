import { ChevronDown } from "lucide-react";
import type { TopicSummary } from "../../api/types";
import { usePref } from "../../lib/prefs";

/**
 * 话题小结（PLAN §6.10 v4.15）：油耗、外观、换电这类说的人多、只是评价的话题，每个一份，在 Idea 页底部，默认收起。
 * 不出 idea，不进场景库。
 */
export default function TopicSummaries({ topics, merged }: { topics: TopicSummary[]; merged?: boolean }) {
  const [open, setOpen] = usePref("ideas:topics", false);
  if (!topics.length) return null;
  return (
    <section className={`card-group topic-summaries${open ? "" : " collapsed"}`}>
      <h2 className="group-title">
        <button type="button" className="group-toggle" aria-expanded={open} onClick={() => setOpen(!open)}>
          <ChevronDown size={16} className="group-caret" aria-hidden="true" />
          <span className="group-name">话题小结</span>
          <span className="meta">
            {topics.length} 个话题 · 车主常聊、但只是评价的话题，不出 idea、不进场景库
          </span>
        </button>
      </h2>
      {open && (
        <div className="topic-list">
          {topics.map((t) => (
            <article className="topic" key={`${t.study_id}-${t.theme}`}>
              <h3>
                {t.theme}
                <span className="meta">
                  {merged ? `${t.study_short} · ` : ""}{t.owners} 位车主 · 正向 {t.positive} · 负向 {t.negative}
                  {t.category ? ` · ${t.category}` : ""}
                </span>
              </h3>
              {t.summary && <p className="topic-summary">{t.summary}</p>}
              {t.quotes.length > 0 && (
                <ul className="topic-quotes">
                  {t.quotes.map((q, i) => (
                    <li key={i}>
                      「{q.quote}」
                      <span className="meta"> —— {[q.vehicle, q.date, q.platform].filter(Boolean).join(" · ")}</span>
                    </li>
                  ))}
                </ul>
              )}
            </article>
          ))}
        </div>
      )}
    </section>
  );
}
