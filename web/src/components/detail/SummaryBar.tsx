import type { CardDetail } from "../../api/types";
import { GENERAL_SCENE } from "../../lib/grouping";
import VehicleTags from "../card/VehicleTags";

/**
 * 详情页概要条（PLAN §7.4 v4.14）：首屏回答「什么场景、谁、什么需求、多少证据」。
 * 用车场景（带场景依据 / 没说明场景的车主数）、角色 / 位置、需求类别、证据（车主、口碑、反向、车型、时间）。
 */
export default function SummaryBar({
  card,
  onBasis,
  onEvidence,
  onCounter,
  onVehicle,
}: {
  card: CardDetail;
  onBasis: () => void;
  onEvidence: () => void;
  onCounter: () => void;
  onVehicle: (seriesId: number) => void;
}) {
  const f = card.fields;
  const note = card.scene_note;
  const general = card.scene === GENERAL_SCENE;
  // 写卡时没有的项会写成「无」，不显示
  const given = (v: string | undefined) => Boolean(v && v.trim() && v.trim() !== "无");
  const role = [f.mainRole, f.mainSeat].filter(given).join(" · ");
  const others = [f.otherRoles, f.otherSeats].filter(given).join(" · ");
  const period = card.first_post && card.last_post
    ? `${card.first_post.slice(0, 7)} ~ ${card.last_post.slice(0, 7)}`
    : "";
  return (
    <div className="summary-bar">
      <div className="sb-cell">
        <span className="sb-label">用车场景</span>
        <span className="sb-value">{card.scene}{f.subScene ? ` › ${f.subScene}` : ""}</span>
        {!general && (note.basis?.length ?? 0) > 0 && (
          <button type="button" className="chain-link sb-sub" onClick={onBasis}>
            场景依据{note.stated ? ` · ${note.stated} 位车主说明了这个场景` : ""} ›
          </button>
        )}
        {general && note.no_scene !== undefined && (
          <span className="sb-sub meta">{note.no_scene} 位车主没说明场景</span>
        )}
        {card.no_scene && note.no_scene === undefined && <span className="sb-sub meta">车主大多没说明场景</span>}
      </div>
      <div className="sb-cell">
        <span className="sb-label">角色 / 位置</span>
        <span className="sb-value">{role || "—"}</span>
        {others && <span className="sb-sub meta">其他：{others}</span>}
      </div>
      <div className="sb-cell">
        <span className="sb-label">需求类别</span>
        <span className="sb-value">{f.valueTheme || "—"}</span>
      </div>
      <div className="sb-cell sb-evidence">
        <span className="sb-label">证据</span>
        <span className="sb-value">
          {card.owner_count} 位车主{card.owner_count === 1 ? "（孤证）" : ""} · {card.review_count} 条口碑 ·{" "}
          {card.counter_count > 0 ? (
            <button type="button" className="chain-link sb-counter" onClick={onCounter}>反向 {card.counter_count}</button>
          ) : (
            "反向 0"
          )}
        </span>
        <span className="sb-sub">
          <VehicleTags vehicles={card.vehicles} limit={3} onPick={onVehicle} />
          {period && <span className="meta"> · {period}</span>}
        </span>
        <button type="button" className="sb-all" onClick={onEvidence}>看全部原文 →</button>
      </div>
    </div>
  );
}
