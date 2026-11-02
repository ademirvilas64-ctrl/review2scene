import type { CardNode } from "../../api/types";
import { ROLE_CLASS } from "../evidence/Highlighter";

/**
 * 左栏拆招链（PLAN §6.5、§7.4）：每个节点显示"k 位车主提到"，点一下右侧只列提到它的口碑；
 * 只有 1 位车主提到的标孤证；洞察由以上证据推导，虚线标注；没有证据的角色列为"未拆"。
 */
export default function BreakdownChain({
  nodes,
  missing,
  hoverKeys,
  active,
  onPick,
}: {
  nodes: CardNode[];
  missing: string[];
  hoverKeys: string[];
  active: string | null;
  onPick: (key: string) => void;
}) {
  return (
    <div className="chain">
      <h3>拆招</h3>
      {nodes.map((n) => (
        <div
          key={n.key}
          className={[
            "chain-node",
            `role-${ROLE_CLASS[n.role] ?? "other"}`,
            n.derived ? "derived" : "",
            hoverKeys.includes(n.key) ? "hover" : "",
            active === n.key ? "active" : "",
          ].join(" ")}
        >
          <div className="chain-label">{n.label}</div>
          <div className="chain-text">{n.text}</div>
          {n.derived ? (
            <div className="meta">由以上证据推导</div>
          ) : (
            <button type="button" className="chain-link" onClick={() => onPick(n.key)}>
              {n.owners} 位车主提到{n.solo ? " · 孤证" : ""} ›
            </button>
          )}
        </div>
      ))}
      {missing.length > 0 && <p className="meta">未拆：{missing.join("、")}（口碑中未提及）</p>}
    </div>
  );
}
