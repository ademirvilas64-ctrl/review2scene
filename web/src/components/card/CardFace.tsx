import { AlertTriangle, ChevronDown, ChevronUp } from "lucide-react";
import type { ReactNode } from "react";
import { Link, useNavigate } from "react-router";
import type { CardFace as Card, CardMark } from "../../api/types";
import { sourcesText } from "../../lib/platforms";
import { detailSearch, DEFAULT_DETAIL } from "../../lib/urlState";
import MarkButton from "../marks/MarkButton";
import PolarityBadge from "./PolarityBadge";
import RelationBadge from "./RelationBadge";
import VehicleTags from "./VehicleTags";

/**
 * 卡面（PLAN §7.3）：上半部分与场景库一致——标题加"产品 / 概念"标签，用车场景、价值主题（需求类别），
 * 故事预览和需求洞察；细线下面是溯源区：来源车型、指向此卡的口碑数、反向声音。
 * v4.10：场景标签只写用车场景，悬停显示场景依据；通用卡里多数车主没说明场景的另加灰色"场景未说明"。
 * fold 是按主题分组时折叠相似卡的开关，放在卡底。
 * v4.12：右上角是标记为入库候选的书签；合并查看时卡顶上多一行来源、编号写全。
 * v4.14：默认是 4 行摘要（类型和编号、标题、场景和需求类别、需求洞察、证据），右下角 ▾ 展开成上面的完整卡面。
 */
export default function CardFace({
  card,
  studyId,
  selectable,
  selected,
  onToggle,
  fold,
  mark,
  source,
  fullNo,
  from,
  compact,
  onToggleFace,
  hideScene,
  hideNeed,
}: {
  card: Card;
  studyId: number;
  selectable?: boolean;
  selected?: boolean;
  onToggle?: () => void;
  fold?: ReactNode;
  mark?: CardMark;
  /** 合并查看：这张卡来自哪个研究、哪些车型 */
  source?: { text: string; title: string };
  /** 合并查看：几个研究都有 03 号，编号写全（R2S-6-03） */
  fullNo?: boolean;
  /** 从哪个列表点进来的，详情页的「返回」回到这里 */
  from?: string;
  /** 摘要卡面（v4.14）；不给就是完整卡面 */
  compact?: boolean;
  /** 摘要模式下单张展开 / 收起；不给就不显示按钮（全部是完整卡面时） */
  onToggleFace?: () => void;
  /** 按场景分组时组名就是场景，摘要里不重复写；按需求类别分组时同理 */
  hideScene?: boolean;
  hideNeed?: boolean;
}) {
  const navigate = useNavigate();
  const base = `/studies/${studyId}/cards/${encodeURIComponent(card.no)}`;
  const evidence = base + detailSearch({ ...DEFAULT_DETAIL, tab: "evidence" });
  const counter = base + detailSearch({ ...DEFAULT_DETAIL, tab: "evidence", view: "counter" });
  const back = from ? { from } : undefined;
  const product = card.type === "产品" ? `产品：${card.product_subcategory}` : `概念：${card.product_subcategory}`;

  const cls = `card-face${compact ? " compact" : ""}${selected ? " selected" : ""}${mark ? " marked" : ""}${fold ? " has-fold" : ""}`;
  const checkbox = selectable && (
    <input
      type="checkbox"
      className="cf-check"
      checked={!!selected}
      onChange={onToggle}
      aria-label={`选择 ${fullNo ? card.no : card.short} ${card.title}`}
    />
  );
  const toggleFace = onToggleFace && (
    <button
      type="button"
      className="cf-expand"
      onClick={onToggleFace}
      aria-expanded={!compact}
      aria-label={compact ? `展开 ${card.title}` : `收起 ${card.title}`}
      title={compact ? "展开这张卡" : "收回摘要"}
    >
      {compact ? <ChevronDown size={15} aria-hidden="true" /> : <ChevronUp size={15} aria-hidden="true" />}
    </button>
  );

  if (compact) {
    const line = [
      !hideScene && card.scene,
      !hideNeed && card.value_theme,
    ].filter(Boolean).join(" · ");
    return (
      <article className={cls} data-card={card.no}>
        {source && <div className="cf-source" title={source.title}>{source.text}</div>}
        <header className="cf-top">
          {checkbox}
          <PolarityBadge polarity={card.polarity} direction={card.direction} />
          <span className="cf-no">{fullNo ? card.no : card.short}</span>
          <span className="spacer" />
          {card.relation !== "新卡" && <RelationBadge relation={card.relation} refs={card.relation_refs} />}
          <MarkButton cardId={card.id} mark={mark} />
        </header>
        <h3 className="cf-title">
          <Link to={base} state={back}>{card.title}</Link>
        </h3>
        {(line || card.no_scene) && (
          <p className="cf-line">
            <span title={card.scene_basis ? `场景依据：${card.scene_basis}` : undefined}>{line}</span>
            {card.no_scene && (
              <span className="tag tag-muted" title="这张卡的车主大多没有交代具体场景">场景未说明</span>
            )}
          </p>
        )}
        <p className="cf-need" title={card.insight ? "需求洞察" : "用户故事"}>{card.insight || card.story_preview}</p>
        <footer className="cf-evline">
          <span className="cf-owners">
            {card.owner_count} 位车主{card.owner_count === 1 ? " · 孤证" : ""}
          </span>
          <span aria-hidden="true">·</span>
          <Link to={evidence} state={back} className="cf-evidence">{card.review_count} 条口碑 →</Link>
          <span aria-hidden="true">·</span>
          {card.counter_count > 0 ? (
            <Link to={counter} state={back} className="cf-counter">反向 {card.counter_count}</Link>
          ) : (
            <span className="cf-counter muted">反向 0</span>
          )}
          {card.vehicles.length > 1 && (
            <span className="cf-owners" title={card.vehicles.map((v) => `${v.name} ${v.reviews}`).join("\n")}>
              · {card.vehicles.length} 款车
            </span>
          )}
          {card.issue_count > 0 && (
            <span className="cf-issue-icon" title={`校验有 ${card.issue_count} 项未通过，详情里可看`}>
              <AlertTriangle size={13} aria-label={`校验有 ${card.issue_count} 项未通过`} />
            </span>
          )}
          <span className="spacer" />
          {toggleFace}
        </footer>
        {fold}
      </article>
    );
  }

  return (
    <article className={cls} data-card={card.no}>
      {source && <div className="cf-source" title={source.title}>{source.text}</div>}
      <header className="cf-top">
        {checkbox}
        <PolarityBadge polarity={card.polarity} direction={card.direction} />
        <span className="cf-no">{fullNo ? card.no : card.short}</span>
        {card.domain && <span className="cf-domain">{card.domain}</span>}
        {card.points?.length ? (
          <span className="cf-point" title={`场景卡包含的要点：${card.points.map((p) => `${p.point} ${p.owners} 位`).join("、")}`}>
            要点 · {card.points.slice(0, 2).map((p) => p.point).join("、")}
            {card.points.length > 2 && ` 等 ${card.points.length} 个`}
          </span>
        ) : (
          card.point && <span className="cf-point" title="要点：这组车主具体在说哪件事">要点 · {card.point}</span>
        )}
        <span className="spacer" />
        <RelationBadge relation={card.relation} refs={card.relation_refs} />
        <MarkButton cardId={card.id} mark={mark} />
      </header>
      <h3 className="cf-title">
        <Link to={base} state={back}>{card.title}</Link>
      </h3>
      <div className="cf-tags">
        {card.product_subcategory && <span className="tag tag-blue">{product}</span>}
        <span className="tag" title={card.scene_basis ? `场景依据：${card.scene_basis}` : "用车场景"}>{card.scene}</span>
        {card.no_scene && (
          <span className="tag tag-muted" title="这张卡的车主大多没有交代具体场景">场景未说明</span>
        )}
        {card.value_theme && <span className="tag" title="需求类别（价值主题）">{card.value_theme}</span>}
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
            onPick={(sid) => navigate(base + detailSearch({ ...DEFAULT_DETAIL, tab: "evidence", veh: sid }), { state: back })}
          />
        </div>
        <div className="cf-links">
          <Link to={evidence} state={back} className="cf-evidence">
            {card.review_count} 条口碑指向此卡 →
          </Link>
          <span className="cf-owners">
            {card.owner_count} 位车主{card.owner_count === 1 ? " · 孤证" : ""}
            {sourcesText(card.sources) && <span className="meta">（{sourcesText(card.sources)}）</span>}
          </span>
          <span className="spacer" />
          {card.counter_count > 0 ? (
            <Link to={counter} state={back} className="cf-counter">
              反向声音 {card.counter_count}
            </Link>
          ) : (
            <span className="cf-counter muted">反向声音 0</span>
          )}
          {toggleFace}
        </div>
      </footer>
      {fold}
    </article>
  );
}
