import type { Relation, RelationRef } from "../../api/types";

/** 与场景库的关系：新卡 / 有相关 #68 #192 / 补证据 → #68（PLAN §6.8、§7.3）。 */
export default function RelationBadge({ relation, refs }: { relation: Relation; refs: RelationRef[] }) {
  const ids = refs.map((r) => `#${r.id}`).join(" ");
  const tip = refs.map((r) => `#${r.id} ${r.title}`).join("\n");
  const cls = relation === "补证据" ? "rel-evidence" : relation === "有相关" ? "rel-related" : "rel-new";
  const text = relation === "补证据" ? `补证据 → ${ids}` : relation === "有相关" ? `有相关 ${ids}` : "新卡";
  return (
    <span className={`relation ${cls}`} title={tip || undefined}>
      {text}
    </span>
  );
}
