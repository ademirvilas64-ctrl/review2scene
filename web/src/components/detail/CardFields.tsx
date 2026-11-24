import { ChevronDown, ChevronUp } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { CardDetail } from "../../api/types";
import Fold from "./Fold";
import VoiceBlock from "./VoiceBlock";

/**
 * "场景卡"页签（PLAN §7.4 v4.14 信息层级）：用户故事（默认 4 行）→ 痛点/期望 → 需求洞察 → 用户原声 →
 * 产品方案、背景信息、导出（默认收起）。用车场景、角色、位置、需求类别、证据数在页头概要条里，这里不重复。
 * 故事每段旁标注依据的节点：悬停时左栏对应节点高亮，点节点标签跳到对应原文。
 */
function Row({ label, value }: { label: string; value: string | null | undefined }) {
  return (
    <>
      <dt>{label}</dt>
      <dd>{value || "—"}</dd>
    </>
  );
}

/** 用户故事：默认显示前 4 行，放不下才出「展开全文」。 */
function Story({
  card,
  onHover,
  onPickNode,
}: {
  card: CardDetail;
  onHover: (keys: string[]) => void;
  onPickNode: (key: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [overflow, setOverflow] = useState(false);
  const bodyRef = useRef<HTMLDivElement>(null);
  const labelOf = Object.fromEntries(card.nodes.map((n) => [n.key, n.label]));

  useEffect(() => {
    setOpen(false);
  }, [card.no]);

  useEffect(() => {
    const el = bodyRef.current;
    if (!el || open) return;
    const check = () => setOverflow(el.scrollHeight > el.clientHeight + 2);
    check();
    const ro = new ResizeObserver(check);
    ro.observe(el);
    return () => ro.disconnect();
  }, [open, card.no]);

  return (
    <>
      <div ref={bodyRef} className={`story-body${open ? "" : " clamped"}${overflow && !open ? " overflowing" : ""}`}>
        {card.story.paragraphs.map((p) => (
          <div
            key={p.no}
            className="story-para"
            onMouseEnter={() => onHover(p.refs)}
            onMouseLeave={() => onHover([])}
          >
            <p>{p.text}</p>
            <div className="para-refs">
              {p.derived ? (
                <span className="ref-chip derived" title="这一段没有直接证据，由以上证据推导">推导</span>
              ) : (
                p.refs.map((k) => (
                  <button type="button" key={k} className="ref-chip" onClick={() => onPickNode(k)}>
                    {labelOf[k] ?? k}
                  </button>
                ))
              )}
            </div>
          </div>
        ))}
      </div>
      {(overflow || open) && (
        <button type="button" className="chain-link story-more" aria-expanded={open} onClick={() => setOpen(!open)}>
          {open ? <ChevronUp size={13} aria-hidden="true" /> : <ChevronDown size={13} aria-hidden="true" />}
          {open ? "收起" : "展开全文"}
        </button>
      )}
    </>
  );
}

export default function CardFields({
  card,
  onHover,
  onPickNode,
  onOpenVoice,
  onAllEvidence,
}: {
  card: CardDetail;
  onHover: (keys: string[]) => void;
  onPickNode: (key: string) => void;
  onOpenVoice: (kind: "support" | "counter", reviewId: number) => void;
  onAllEvidence: () => void;
}) {
  const [nickname, setNickname] = useState(false);
  const f = card.fields;
  const isProduct = f.type === "产品";

  return (
    <div className="card-fields">
      <section>
        <dl className="fields">
          <dt>用户故事</dt>
          <dd>
            <Story card={card} onHover={onHover} onPickNode={onPickNode} />
          </dd>
          <Row label="痛点/期望" value={f.pain} />
          <Row label="需求洞察" value={f.insight} />
        </dl>
      </section>

      <VoiceBlock
        support={card.voices.support}
        counter={card.voices.counter}
        reviewCount={card.review_count}
        onOpen={onOpenVoice}
        onAll={onAllEvidence}
      />

      <Fold id="product" title="产品方案" summary={`${isProduct ? "产品" : "概念"}：${f.productSubcategory || "—"}`}>
        <dl className="fields">
          {isProduct ? (
            <>
              <Row label="产品族" value={f.productFamily} />
              <Row label="产品名称" value={f.productSubcategory} />
              <Row label="功能逻辑" value={f.featureLogic} />
            </>
          ) : (
            <>
              <Row label="概念名称" value={f.productSubcategory} />
              <Row label="概念类别" value={card.category} />
              <Row label="概念介绍" value={f.featureLogic} />
            </>
          )}
        </dl>
      </Fold>

      <Fold id="background" title="背景信息" summary="市场级别、定位、子场景、用车阶段、信息来源">
        <dl className="fields">
          <Row label="市场级别" value={f.market} />
          {!f.mainScene && <Row label="场景" value="车主未说明（定位、主场景、子场景、用车阶段留空，入库审核时再补）" />}
          <Row label="定位" value={f.positioning} />
          <Row label="子场景" value={f.subScene || (f.mainScene ? "不判定，入库审核时可补" : "")} />
          <Row label="用车阶段" value={f.stage || (f.mainScene ? "不判定，入库审核时可补" : "")} />
          <Row label="信息来源" value={f.source} />
          {/* 用户价值 KANO 自 v4.10 起停用，只在之前的卡上显示 */}
          {f.userValue && <Row label="用户价值" value={f.userValue} />}
        </dl>
      </Fold>

      <Fold id="export" title="导出本卡证据">
        <div className="row">
          <a className="button secondary" href={`/api/cards/${encodeURIComponent(card.no)}/evidence.csv?nickname=${nickname}`}>
            本卡证据 CSV
          </a>
          <label className="check">
            <input type="checkbox" checked={nickname} onChange={(e) => setNickname(e.target.checked)} />
            包含车主昵称
          </label>
        </div>
      </Fold>
    </div>
  );
}
