import { AlertTriangle } from "lucide-react";
import type { ReactNode } from "react";
import { Link, useNavigate } from "react-router";
import type { CardFace as Card } from "../../api/types";
import { detailSearch, DEFAULT_DETAIL } from "../../lib/urlState";
import PolarityBadge from "./PolarityBadge";
import RelationBadge from "./RelationBadge";
import VehicleTags from "./VehicleTags";

/**
 * 卡面（PLAN §7.3）：上半部分与场景库一致——标题加"产品 / 概念"标签，主场景、子场景、用车阶段、价值主题，
 * 故事预览和需求洞察；细线下面是溯源区：来源车型、指向此卡的口碑数、反向声音。
 * 场景未说明的卡（v4.8）场景标签处写"场景未说明"；fold 是按主题分组时折叠相似卡的开关，放在卡底。
 */
export default function CardFace({
  card,
  studyId,
  selectable,
  selected,
  onToggle,
  fold,
}: {
  card: Card;
  studyId: number;
  selectable?: boolean;
  selected?: boolean;
  onToggle?: () => void;
  fold?: ReactNode;
}) {
  const navigate = useNavigate();
  const base = `/studies/${studyId}/cards/${encodeURIComponent(card.no)}`;
  const evidence = base + detailSearch({ ...DEFAULT_DETAIL, tab: "evidence" });
  const counter = base + detailSearch({ ...DEFAULT_DETAIL, tab: "evidence", view: "counter" });
  const product = card.type === "产品" ? `产品：${card.product_subcategory}` : `概念：${card.product_subcategory}`;

  return (
    <article className={`card-face${selected ? " selected" : ""}${fold ? " has-fold" : ""}`}>
      <header className="cf-top">
        {selectable && (
          <input
            type="checkbox"
            className="cf-check"
            checked={!!selected}
            onChange={onToggle}
            aria-label={`选择 ${card.short} ${card.title}`}
          />
        )}
        <PolarityBadge polarity={card.polarity} direction={card.direction} />
        <span className="cf-no">{card.short}</span>
        {card.domain && <span className="cf-domain">{card.domain}</span>}
        {card.point && <span className="cf-point" title="要点：这组车主具体在说哪件事">要点 · {card.point}</span>}
        <span className="spacer" />
        <RelationBadge relation={card.relation} refs={card.relation_refs} />
      </header>
      <h3 className="cf-title">
        <Link to={base}>{card.title}</Link>
      </h3>
      <div className="cf-tags">
        {card.product_subcategory && <span className="tag tag-blue">{product}</span>}
        {card.no_scene ? (
          <span className="tag tag-muted" title="这组车主没有交代具体场景">场景未说明</span>
        ) : (
          <>
            <span className="tag">{card.main_scene_label}</span>
            <span className="tag">{card.sub_scene}</span>
            <span className="tag">{card.stage}</span>
          </>
        )}
        <span className="tag">{card.value_theme}</span>
      </div>
      <p className="cf-story">{card.story_preview}</p>
      {card.insight && (
        <p className="cf-insight">
          <span className="cf-insight-label">需求洞察</span>
          {card.insight}
        </p>
      )}
      {card.issue_count > 0 && (
        <p className="cf-issues">
          <AlertTriangle size={13} aria-hidden="true" /> 校验有 {card.issue_count} 项未通过，详情里可看
        </p>
      )}
      <footer className="cf-trace">
        <div className="cf-vehicles">
          <span className="cf-label">来源车型</span>
          <VehicleTags
            vehicles={card.vehicles}
            onPick={(sid) => navigate(base + detailSearch({ ...DEFAULT_DETAIL, tab: "evidence", veh: sid }))}
          />
        </div>
        <div className="cf-links">
          <Link to={evidence} className="cf-evidence">
            {card.review_count} 条口碑指向此卡 →
          </Link>
          <span className="cf-owners">
            {card.owner_count} 位车主{card.owner_count === 1 ? " · 孤证" : ""}
          </span>
          <span className="spacer" />
          {card.counter_count > 0 ? (
            <Link to={counter} className="cf-counter">
              反向声音 {card.counter_count}
            </Link>
          ) : (
            <span className="cf-counter muted">反向声音 0</span>
          )}
        </div>
      </footer>
      {fold}
    </article>
  );
}
