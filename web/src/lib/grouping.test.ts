import { describe, expect, it } from "vitest";
import type { CardFace } from "../api/types";
import { groupCards, pointGroups, sceneText } from "./grouping";

function card(over: Partial<CardFace>): CardFace {
  return {
    id: 1, no: "R2S-1-01", short: "R2S-01", short_no: 1, polarity: "好评", direction: "正向", theme: "车载冰箱",
    point: "冷热饮", point_owners: 1, no_scene: false, title: "t", type: "概念", product_subcategory: "出行补给管家",
    category: "概念 - 出游探索", positioning: "家庭", domain: "家庭", main_scene: "家庭 - 中长途出游",
    main_scene_label: "中长途出游", sub_scene: "大家庭满员出行", stage: "在车内 - 行驶中", value_theme: "关怀陪伴",
    user_value: "魅力 - 中需求", story_preview: "", insight: "", review_count: 1, owner_count: 1, counter_count: 0,
    relation: "新卡", relation_refs: [], issue_count: 0, vehicles: [{ series_id: 1, name: "问界M9", reviews: 1 }], ...over,
  };
}

const NO_SCENE = { no_scene: true, main_scene: null, sub_scene: null, stage: null, domain: "", main_scene_label: "" };

describe("卡片分组", () => {
  const cards = [
    // 冰箱"冷热饮"：两个场景版本，车主多的是代表卡
    card({ id: 1, short_no: 3, owner_count: 4, point_owners: 9, domain: "个人" }),
    card({ id: 2, short_no: 1, owner_count: 5, point_owners: 9 }),
    // 冰箱"制冷效果"：负向，场景未说明
    card({ id: 3, short_no: 2, point: "制冷效果", direction: "负向", polarity: "不满", owner_count: 6, point_owners: 6, ...NO_SCENE }),
    card({
      id: 4, short_no: 4, theme: "停车", point: "窄车位", domain: "通用", owner_count: 3, point_owners: 3,
      vehicles: [{ series_id: 1, name: "问界M9", reviews: 3 }, { series_id: 2, name: "蔚来ES9", reviews: 2 }],
    }),
  ];
  const themes = { 车载冰箱: { category: "座舱舒适", owners: 40 }, 停车: { category: "驾驶辅助与安全", owners: 60 } };

  it("按主题：主题按提及车主数排序，主题内同一要点的场景版本收在代表卡下", () => {
    const groups = groupCards(cards, "theme", themes);
    expect(groups.map((g) => g.title)).toEqual(["停车", "车载冰箱"]);
    const fridge = groups[1];
    expect(fridge.subtitle).toBe("座舱舒适 · 40 位车主提到 · 3 张卡 · 2 个要点");
    expect(fridge.points?.map((p) => [p.point, p.owners, p.lead.id, p.rest.map((c) => c.id)])).toEqual([
      ["冷热饮", 9, 2, [1]],
      ["制冷效果", 6, 3, []],
    ]);
  });

  it("同一要点的正负两个方向是两组", () => {
    const groups = pointGroups([card({ id: 1 }), card({ id: 2, direction: "负向", polarity: "不满" })]);
    expect(groups.length).toBe(2);
  });

  it("老研究没有要点：每张卡各成一组", () => {
    expect(pointGroups([card({ id: 1, point: null }), card({ id: 2, point: null })]).length).toBe(2);
  });

  it("按场景：场景未说明的卡单独一组", () => {
    const groups = groupCards(cards, "scene");
    expect(groups.map((g) => g.title).sort()).toEqual(["中长途出游 › 大家庭满员出行", "场景未说明"].sort());
    expect(sceneText(cards[2])).toBe("场景未说明");
    expect(sceneText(cards[1])).toBe("中长途出游 › 大家庭满员出行 › 在车内 - 行驶中");
  });

  it("按车型：多车型卡在每个来源车型下面都出现", () => {
    const groups = groupCards(cards, "vehicle");
    expect(groups.find((g) => g.title === "问界M9")?.cards.length).toBe(4);
    expect(groups.find((g) => g.title === "蔚来ES9")?.cards.map((c) => c.id)).toEqual([4]);
  });

  it("不分组时保持一组", () => {
    expect(groupCards(cards, "none")[0].cards.length).toBe(4);
  });
});
