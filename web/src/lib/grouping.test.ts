import { describe, expect, it } from "vitest";
import type { CardFace } from "../api/types";
import { GENERAL_SCENE, groupCards, needOf, pointGroups, sceneText } from "./grouping";

function card(over: Partial<CardFace>): CardFace {
  return {
    id: 1, no: "R2S-1-01", short: "R2S-01", short_no: 1, polarity: "好评", direction: "正向", theme: "车载冰箱",
    point: "冷热饮", point_owners: 1, scene: "家庭 - 中长途出游", no_scene: false, scene_basis: "「带全家去海南」", points: null,
    title: "t", type: "概念", product_subcategory: "出行补给管家",
    category: "概念 - 出游探索", positioning: "家庭", domain: "家庭", main_scene: "家庭 - 中长途出游",
    main_scene_label: "中长途出游", sub_scene: null, stage: null, value_theme: "关怀陪伴",
    user_value: null, story_preview: "", insight: "", review_count: 1, owner_count: 1, counter_count: 0,
    relation: "新卡", relation_refs: [], issue_count: 0, vehicles: [{ series_id: 1, name: "问界M9", reviews: 1 }], ...over,
  };
}

const GENERAL = {
  scene: GENERAL_SCENE, main_scene: GENERAL_SCENE, main_scene_label: GENERAL_SCENE, domain: "通用", no_scene: true,
  scene_basis: null,
};
// 按场景分组的顺序：工作、家庭、个人在前，通用最后（接口给出）
const ORDER = [
  "工作 - 工作代步", "工作 - 休闲商务社交", "工作 - 正式商务接送", "家庭 - 中长途出游", "家庭 - 家庭短途出游",
  "家庭 - 家人日常接送", "个人 - 城市休闲", "个人 - 户外探索", "个人 - 车内独处", GENERAL_SCENE,
];

describe("卡片分组", () => {
  const cards = [
    // 冰箱"冷热饮"：两个场景版本，车主多的是代表卡
    card({ id: 1, short_no: 3, owner_count: 4, point_owners: 9, scene: "个人 - 车内独处", main_scene: "个人 - 车内独处", domain: "个人" }),
    card({ id: 2, short_no: 1, owner_count: 5, point_owners: 9 }),
    // 冰箱"制冷效果"：负向，通用卡，车主大多没说明场景
    card({ id: 3, short_no: 2, point: "制冷效果", direction: "负向", polarity: "不满", owner_count: 6, point_owners: 6,
      value_theme: "其他", ...GENERAL }),
    card({
      id: 4, short_no: 4, theme: "停车", point: "窄车位", owner_count: 3, point_owners: 3, value_theme: "安全安心",
      scene: "工作 - 正式商务接送", main_scene: "工作 - 正式商务接送", domain: "工作",
      vehicles: [{ series_id: 1, name: "问界M9", reviews: 3 }, { series_id: 2, name: "蔚来ES9", reviews: 2 }],
    }),
  ];
  const themes = { 车载冰箱: { category: "座舱舒适", owners: 40 }, 停车: { category: "驾驶辅助与安全", owners: 60 } };

  it("按场景：只按用车场景一级，工作、家庭、个人在前，通用最后；组内按车主数排", () => {
    const groups = groupCards(cards, "scene", themes, ORDER);
    expect(groups.map((g) => g.title)).toEqual(["工作 - 正式商务接送", "家庭 - 中长途出游", "个人 - 车内独处", GENERAL_SCENE]);
    expect(groups[3].subtitle).toBe("1 张 · 其中 1 张车主大多没说明场景");
    const many = groupCards([card({ id: 7, short_no: 7, owner_count: 2 }), card({ id: 8, short_no: 8, owner_count: 9 })], "scene", {}, ORDER);
    expect(many[0].cards.map((c) => c.id)).toEqual([8, 7]);
  });

  it("按场景：老研究里场景未说明的卡归通用组", () => {
    const old = card({ id: 9, scene: GENERAL_SCENE, main_scene: null, main_scene_label: "", no_scene: true });
    const groups = groupCards([old, cards[1]], "scene", {}, ORDER);
    expect(groups.map((g) => g.title)).toEqual(["家庭 - 中长途出游", GENERAL_SCENE]);
    expect(sceneText(old)).toBe("场景未说明");
  });

  it("按需求类别：按卡数排，其他放最后；老卡填了两个价值主题按第一个算", () => {
    const more = [...cards, card({ id: 5, short_no: 5, value_theme: "社交价值,关怀陪伴" })];
    const groups = groupCards(more, "value");
    expect(groups.map((g) => [g.title, g.cards.length])).toEqual(
      [["关怀陪伴", 2], ["安全安心", 1], ["社交价值", 1], ["其他", 1]]);
    expect(needOf(more[4])).toBe("社交价值");
  });

  it("按主题：主题按提及车主数排序，主题内同一要点的场景版本收在代表卡下", () => {
    const groups = groupCards(cards, "theme", themes);
    expect(groups.map((g) => g.title)).toEqual(["停车", "车载冰箱"]);
    const fridge = groups[1];
    expect(fridge.subtitle).toBe("座舱舒适 · 40 位车主提到 · 3 张卡");
    expect(fridge.points?.map((p) => [p.point, p.owners, p.lead.id, p.rest.map((c) => c.id)])).toEqual([
      ["冷热饮", 9, 2, [1]],
      ["制冷效果", 6, 3, []],
    ]);
  });

  it("按主题：场景卡（主题 × 场景）各成一组，标题行写场景卡张数", () => {
    const scene = card({ id: 6, short_no: 6, point: null, points: [{ point: "冷热饮", owners: 3 }, { point: "制冷快", owners: 1 }] });
    const groups = groupCards([scene, cards[2]], "theme", themes);
    expect(groups[0].subtitle).toBe("座舱舒适 · 40 位车主提到 · 2 张卡 · 其中场景卡 1 张");
    expect(groups[0].points?.map((p) => p.lead.id).sort()).toEqual([3, 6]);
  });

  it("同一要点的正负两个方向是两组", () => {
    const groups = pointGroups([card({ id: 1 }), card({ id: 2, direction: "负向", polarity: "不满" })]);
    expect(groups.length).toBe(2);
  });

  it("老研究没有要点：每张卡各成一组", () => {
    expect(pointGroups([card({ id: 1, point: null }), card({ id: 2, point: null })]).length).toBe(2);
  });

  it("场景写法：v4.10 起只写用车场景，老卡写场景单元", () => {
    expect(sceneText(cards[1])).toBe("家庭 - 中长途出游");
    expect(sceneText(card({ sub_scene: "大家庭满员出行", stage: "在车内 - 行驶中" }))).toBe(
      "中长途出游 › 大家庭满员出行 › 在车内 - 行驶中");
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
