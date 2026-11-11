import { AlertTriangle } from "lucide-react";
import { useState } from "react";
import type { CardDetail } from "../../api/types";

/**
 * "场景卡"页签：与场景库详情同结构（PLAN §7.4、附录 A）——用户场景、背景信息、产品方案。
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

export default function CardFields({
  card,
  onHover,
  onPickNode,
}: {
  card: CardDetail;
  onHover: (keys: string[]) => void;
  onPickNode: (key: string) => void;
}) {
  const [nickname, setNickname] = useState(false);
  const f = card.fields;
  const labelOf = Object.fromEntries(card.nodes.map((n) => [n.key, n.label]));
  const isProduct = f.type === "产品";

  return (
    <div className="card-fields">
      {card.issues.length > 0 && (
        <div className="warn-box">
          <b>
            <AlertTriangle size={14} aria-hidden="true" /> 校验未通过
          </b>
          <ul>
            {card.issues.map((i) => (
              <li key={i}>{i}</li>
            ))}
          </ul>
        </div>
      )}

      <section>
        <h3>用户场景</h3>
        <dl className="fields">
          <dt>用户故事</dt>
          <dd>
            <p className="story-title">[{card.story.title}]</p>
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
          </dd>
          <Row label="痛点/期望" value={f.pain} />
          <Row label="需求洞察" value={f.insight} />
          <Row label="价值主题" value={f.valueTheme} />
          {/* 用户价值 KANO 自 v4.10 起停用，只在之前的卡上显示 */}
          {f.userValue && <Row label="用户价值" value={f.userValue} />}
          <Row label="信息来源" value={f.source} />
        </dl>
      </section>

      <section>
        <h3>产品方案</h3>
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
      </section>

      <section>
        <h3>背景信息</h3>
        <dl className="fields">
          <Row label="市场级别" value={f.market} />
          {!f.mainScene && <Row label="场景" value="车主未说明（定位、主场景、子场景、用车阶段留空，入库审核时再补）" />}
          <Row label="定位" value={f.positioning} />
          <Row label="用车场景" value={f.mainScene} />
          <Row label="子场景" value={f.subScene || (f.mainScene ? "不判定，入库审核时可补" : "")} />
          <Row label="主要角色" value={f.mainRole} />
          <Row label="主角位置" value={f.mainSeat} />
          <Row label="其他角色" value={f.otherRoles} />
          <Row label="其他位置" value={f.otherSeats} />
          <Row label="用车阶段" value={f.stage || (f.mainScene ? "不判定，入库审核时可补" : "")} />
        </dl>
      </section>

      <section>
        <h3>导出</h3>
        <div className="row">
          <a className="button secondary" href={`/api/cards/${encodeURIComponent(card.no)}/evidence.csv?nickname=${nickname}`}>
            本卡证据 CSV
          </a>
          <label className="check">
            <input type="checkbox" checked={nickname} onChange={(e) => setNickname(e.target.checked)} />
            包含车主昵称
          </label>
        </div>
      </section>
    </div>
  );
}
