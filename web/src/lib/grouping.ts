import type { CardFace, CardList, Direction } from "../api/types";
import type { GroupBy } from "./urlState";

/** 同一主题、同一要点、同一方向的卡（PLAN §7.3 v4.8）：只露出车主最多的那张，其余场景版本折叠在它下面。 */
export interface PointGroup {
  key: string;
  point: string;
  direction: Direction;
  owners: number;
  lead: CardFace;
  rest: CardFace[];
}

export interface CardGroup {
  key: string;
  title: string;
  subtitle: string;
  cards: CardFace[];
  /** 只在按主题分组时有：主题内的要点组，按车主数降序 */
  points?: PointGroup[];
}

export const NO_SCENE = "场景未说明";

function collect(cards: CardFace[], keyOf: (c: CardFace) => string[]): Map<string, CardFace[]> {
  const groups = new Map<string, CardFace[]>();
  for (const c of cards) {
    for (const key of keyOf(c)) {
      const list = groups.get(key) ?? [];
      list.push(c);
      groups.set(key, list);
    }
  }
  return groups;
}

function bySize(a: CardGroup, b: CardGroup): number {
  return b.cards.length - a.cards.length || a.title.localeCompare(b.title, "zh");
}

function byOwners(a: CardFace, b: CardFace): number {
  return b.owner_count - a.owner_count || a.short_no - b.short_no;
}

/** 卡上的场景说明：主场景 › 子场景 › 用车阶段，没说明场景的写"场景未说明"。 */
export function sceneText(c: CardFace): string {
  return c.no_scene || !c.main_scene ? NO_SCENE : `${c.main_scene_label} › ${c.sub_scene} › ${c.stage}`;
}

/** 主题内按"要点 + 方向"分组；要点归并之前的老研究没有要点，每张卡各成一组。 */
export function pointGroups(cards: CardFace[]): PointGroup[] {
  const groups = collect(cards, (c) => [`${c.point ?? `#${c.id}`}|${c.direction}`]);
  return [...groups.entries()]
    .map(([key, list]) => {
      const [lead, ...rest] = [...list].sort(byOwners);
      return {
        key: `${lead.theme}|${key}`,
        point: lead.point ?? lead.title,
        direction: lead.direction,
        owners: Math.max(lead.point_owners ?? 0, lead.owner_count),
        lead,
        rest,
      };
    })
    .sort((a, b) => b.owners - a.owners || a.lead.short_no - b.lead.short_no);
}

/**
 * 卡片分组（PLAN §7.3）：按主题时主题按提及车主数排序，主题内按要点分组、相似的场景版本折叠；
 * 按车型时多车型卡在每个来源车型下面都出现。
 */
export function groupCards(cards: CardFace[], by: GroupBy, themes: CardList["themes"] = {}): CardGroup[] {
  if (by === "none") return [{ key: "all", title: "全部场景卡", subtitle: `${cards.length} 张`, cards }];

  if (by === "theme") {
    const groups = collect(cards, (c) => [c.theme]);
    return [...groups.entries()]
      .map(([theme, list]) => {
        const points = pointGroups(list);
        const info = themes[theme];
        const head = info ? [info.category, `${info.owners} 位车主提到`] : [];
        return {
          key: theme,
          title: theme,
          subtitle: [...head, `${list.length} 张卡`, `${points.length} 个要点`].join(" · "),
          cards: points.flatMap((p) => [p.lead, ...p.rest]),
          points,
          weight: info?.owners ?? list.reduce((sum, c) => sum + c.owner_count, 0),
        };
      })
      .sort((a, b) => b.weight - a.weight || a.title.localeCompare(b.title, "zh"))
      .map(({ weight: _weight, ...g }) => g);
  }

  const keyOf: Record<Exclude<GroupBy, "none" | "theme">, (c: CardFace) => string[]> = {
    scene: (c) => [c.no_scene || !c.main_scene ? NO_SCENE : `${c.main_scene_label} › ${c.sub_scene}`],
    value: (c) => [c.user_value || "未填"],
    product: (c) => [`${c.type}：${c.product_subcategory || "未定"}`],
    vehicle: (c) => c.vehicles.map((v) => v.name),
  };
  const groups = collect(cards, keyOf[by]);
  return [...groups.entries()]
    .map(([key, list]) => ({
      key,
      title: key,
      subtitle: `${list.length} 张`,
      cards: [...list].sort((a, b) => a.short_no - b.short_no),
    }))
    .sort(bySize);
}
