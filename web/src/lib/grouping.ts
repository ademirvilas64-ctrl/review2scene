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

export const GENERAL_SCENE = "通用 / 特殊场景";
const TAIL_NEEDS = ["其他", "未填"];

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
  return b.owner_count - a.owner_count || byNo(a, b);
}

/** 按编号排；合并查看时几个研究都有 01 号，先按研究排。 */
function byNo(a: CardFace, b: CardFace): number {
  return (a.study_id ?? 0) - (b.study_id ?? 0) || a.short_no - b.short_no;
}

/** 卡上的场景写法：v4.10 起只有用车场景；之前的卡是 主场景 › 子场景 › 用车阶段，场景为空的写"场景未说明"。 */
export function sceneText(c: CardFace): string {
  if (!c.main_scene) return "场景未说明";
  return c.sub_scene ? `${c.main_scene_label} › ${c.sub_scene} › ${c.stage}` : c.main_scene;
}

/** 卡的需求类别（价值主题）；v4.10 前个别卡填了两个，按第一个算。 */
export function needOf(c: CardFace): string {
  return (c.value_theme || "").split(/[,，、]/)[0].trim() || "未填";
}

/** 主题内按"要点 + 方向"分组：v4.10 前同一要点的场景版本收在一组；场景卡（v4.11）和老研究没有要点的卡各成一组。 */
export function pointGroups(cards: CardFace[]): PointGroup[] {
  // 合并查看时，不同研究里同名主题、同名要点的卡不折叠到一起（各自是一张完整的卡）
  const groups = collect(cards, (c) => [`${c.study_id ?? ""}|${c.point ?? `#${c.id}`}|${c.direction}`]);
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
    .sort((a, b) => b.owners - a.owners || byNo(a.lead, b.lead));
}

/**
 * 卡片分组（PLAN §7.3）：
 * - 按场景（默认，v4.10）：只按用车场景一级分组，工作、家庭、个人在前，通用最后（sceneOrder）；组内按车主数、编号排。
 * - 按需求类别（价值主题）：按卡数排，"其他"最后；组内按车主数、编号排。
 * - 按主题：主题按提及车主数排序，主题内按要点分组、相似的场景版本折叠。
 * - 按车型：多车型卡在每个来源车型下面都出现。
 */
export function groupCards(
  cards: CardFace[], by: GroupBy, themes: CardList["themes"] = {}, sceneOrder: string[] = [],
): CardGroup[] {
  if (by === "none") return [{ key: "all", title: "全部场景卡", subtitle: `${cards.length} 张`, cards }];

  if (by === "theme") {
    const groups = collect(cards, (c) => [c.theme]);
    return [...groups.entries()]
      .map(([theme, list]) => {
        const points = pointGroups(list);
        const info = themes[theme];
        const head = info ? [info.category, `${info.owners} 位车主提到`] : [];
        const sceneCards = list.filter((c) => c.points?.length).length;
        return {
          key: theme,
          title: theme,
          subtitle: [...head, `${list.length} 张卡`, ...(sceneCards ? [`其中场景卡 ${sceneCards} 张`] : [])].join(" · "),
          cards: points.flatMap((p) => [p.lead, ...p.rest]),
          points,
          weight: info?.owners ?? list.reduce((sum, c) => sum + c.owner_count, 0),
        };
      })
      .sort((a, b) => b.weight - a.weight || a.title.localeCompare(b.title, "zh"))
      .map(({ weight: _weight, ...g }) => g);
  }

  if (by === "scene") {
    const rank = (scene: string) => {
      const i = sceneOrder.indexOf(scene);
      return i >= 0 ? i : scene === GENERAL_SCENE ? Number.MAX_SAFE_INTEGER : sceneOrder.length;
    };
    return [...collect(cards, (c) => [c.scene]).entries()]
      .map(([scene, list]) => {
        const unstated = list.filter((c) => c.no_scene).length;
        return {
          key: scene,
          title: scene,
          subtitle: `${list.length} 张` + (unstated ? ` · 其中 ${unstated} 张车主大多没说明场景` : ""),
          cards: [...list].sort(byOwners),
        };
      })
      .sort((a, b) => rank(a.key) - rank(b.key) || a.title.localeCompare(b.title, "zh"));
  }

  if (by === "value") {
    const tail = (need: string) => (TAIL_NEEDS.includes(need) ? 1 : 0);
    return [...collect(cards, (c) => [needOf(c)]).entries()]
      .map(([need, list]) => ({ key: need, title: need, subtitle: `${list.length} 张`, cards: [...list].sort(byOwners) }))
      .sort((a, b) => tail(a.key) - tail(b.key) || bySize(a, b));
  }

  const keyOf: Record<"product" | "vehicle", (c: CardFace) => string[]> = {
    product: (c) => [`${c.type}：${c.product_subcategory || "未定"}`],
    vehicle: (c) => c.vehicles.map((v) => v.name),
  };
  const groups = collect(cards, keyOf[by]);
  return [...groups.entries()]
    .map(([key, list]) => ({
      key,
      title: key,
      subtitle: `${list.length} 张`,
      cards: [...list].sort(byNo),
    }))
    .sort(bySize);
}
