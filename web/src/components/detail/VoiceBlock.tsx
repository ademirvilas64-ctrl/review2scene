import { ChevronDown, ChevronUp } from "lucide-react";
import { useMemo, useState } from "react";
import type { Voice } from "../../api/types";
import Highlighter, { type HlSpan } from "../evidence/Highlighter";

/** 默认露出几条：支持 2 条、反向 1 条（和导出的典型原声一致） */
const SHOW_SUPPORT = 2;
const SHOW_COUNTER = 1;

function VoiceRow({ voice, kind, onOpen }: { voice: Voice; kind: "support" | "counter"; onOpen: () => void }) {
  const spans: HlSpan[] = useMemo(
    () => voice.marks.map((m) => ({ ...m, label: kind === "counter" ? "反向" : m.label, kind })),
    [voice, kind],
  );
  const where = [
    voice.title ? `《${voice.title}》` : "",
    [voice.vehicle, voice.spec].filter(Boolean).join(" "),
    voice.date ?? "",
    voice.platform,
  ].filter(Boolean);
  return (
    <div className={`voice voice-${kind}`}>
      <span className={`voice-kind ${kind}`}>{kind === "support" ? "支持" : "反向"}</span>
      <div className="voice-body">
        <p className="voice-text">
          「{voice.lead && "…"}
          <Highlighter text={voice.text} spans={spans} />
          {voice.tail && "…"}」
        </p>
        <p className="meta voice-meta">
          {where.join(" · ")}
          {kind === "support" && voice.hits.length > 0 && ` · 命中：${voice.hits.map((h) => h.label).join(" ")}`}
          <button type="button" className="chain-link voice-open" onClick={onOpen}>看完整原文 ›</button>
        </p>
      </div>
    </div>
  );
}

/**
 * 用户原声（PLAN §7.4 v4.14）：需求洞察下面摘 2 条支持 + 1 条反向的车主原话，逐字、带高亮；
 * 「再看」原地多展开几条；「看完整原文」跳到口碑原文页签、选中这条、定位到高亮处。
 */
export default function VoiceBlock({
  support,
  counter,
  reviewCount,
  onOpen,
  onAll,
}: {
  support: Voice[];
  counter: Voice[];
  reviewCount: number;
  onOpen: (kind: "support" | "counter", reviewId: number) => void;
  onAll: () => void;
}) {
  const [more, setMore] = useState(false);
  if (!support.length && !counter.length) return null;
  const shownSupport = more ? support : support.slice(0, SHOW_SUPPORT);
  const shownCounter = more ? counter : counter.slice(0, SHOW_COUNTER);
  const extra = support.length + counter.length - Math.min(support.length, SHOW_SUPPORT) - Math.min(counter.length, SHOW_COUNTER);
  return (
    <section className="voices" aria-label="用户原声">
      <h3>用户原声</h3>
      {shownSupport.map((v) => (
        <VoiceRow key={`s${v.review_id}`} voice={v} kind="support" onOpen={() => onOpen("support", v.review_id)} />
      ))}
      {shownCounter.map((v) => (
        <VoiceRow key={`c${v.review_id}`} voice={v} kind="counter" onOpen={() => onOpen("counter", v.review_id)} />
      ))}
      {!counter.length && <p className="meta voice-none">这张卡没有反向声音。</p>}
      <p className="meta voice-legend">
        <span className="voice-kind support">支持</span>车主说的就是这张卡里的体验。
        <span className="voice-kind counter">反向</span>同一主题下评价方向相反的说法，用来看这件事有没有争议。
      </p>
      <div className="voice-actions">
        {extra > 0 && (
          <button type="button" className="chip" onClick={() => setMore(!more)} aria-expanded={more}>
            {more ? <ChevronUp size={13} aria-hidden="true" /> : <ChevronDown size={13} aria-hidden="true" />}
            {more ? "收起" : `再看 ${extra} 条`}
          </button>
        )}
        <span className="spacer" />
        <button type="button" className="chain-link" onClick={onAll}>全部 {reviewCount} 条原文 →</button>
      </div>
    </section>
  );
}
