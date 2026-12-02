import { describe, expect, it } from "vitest";
import type { CardFace, CardMark } from "../api/types";
import { GENERAL_SCENE } from "./grouping";
import {
  DEFAULT_IDEA_LIST, groupIdeas, ideaDirection, ideaListSearch, matchesIdea, parseIdeaList, sceneDirectory,
} from "./ideas";

function idea(over: Partial<CardFace>): CardFace {
  return {
    id: 1, no: "R2S-11-01", short: "R2S-01", short_no: 1, polarity: "不满", direction: "负向", theme: "后备箱空间",
    point: null, point_owners: 0, scene: "工作 - 休闲商务社交", no_scene: false, scene_basis: null, points: null,
    title: "饭局后叫代驾，后备箱要当场腾空", type: "概念", product_subcategory: "代驾交接",
    category: "概念 - 事务随行", positioning: "工作", domain: "工作", main_scene: "工作 - 休闲商务社交",
    main_scene_label: "休闲商务社交", sub_scene: null, stage: null, value_theme: "便利效率",
    user_value: null, story_preview: "", insight: "商务饭局后叫代驾，需要更好地管理车里的物品", review_count: 2,
    owner_count: 2, counter_count: 0, relation: "新卡", relation_refs: [], issue_count: 0,
    vehicles: [{ series_id: 7, name: "Panamera", reviews: 2 }], kind: "idea",
    need: "商务饭局后叫代驾，后备箱的东西得当场挪到后座，需要更好地管理车里的物品",
    solutions: [{ text: "饭局当天提前提醒腾出后备箱" }, { text: "车内物品分区记录" }],
    agent_direction: "座舱空间服务", evidence_level: "story", also_scenes: [], eval_count: 0, ...over,
  };
}

const ORDER = [
  "工作 - 工作代步", "工作 - 休闲商务社交", "工作 - 正式商务接送", "家庭 - 中长途出游", "家庭 - 家庭短途出游",
  "家庭 - 家人日常接送", "个人 - 城市休闲", "个人 - 户外探索", "个人 - 车内独处", GENERAL_SCENE,
];

describe("Idea 页", () => {
  it("网址里的筛选能写进去、读回来，乱填的丢掉", () => {
    const state = { ...DEFAULT_IDEA_LIST, dir: "身心关怀", veh: [101], plat: "xhs" as const, marked: "marked" as const, q: "腰 长途" };
    const search = ideaListSearch(state);
    expect(parseIdeaList(new URLSearchParams(search))).toEqual(state);
    expect(ideaListSearch(DEFAULT_IDEA_LIST)).toBe("");
    const bad = parseIdeaList(new URLSearchParams("dir=外观&mark=x&plat=dy&veh=abc"));
    expect(bad).toEqual(DEFAULT_IDEA_LIST);
    // 合并查看：只看的研究要在合并的研究里
    const merged = parseIdeaList(new URLSearchParams("studies=4,6&st=6&st=9"));
    expect(merged.studies).toEqual([4, 6]);
    expect(merged.study).toEqual([6]);
  });

  it("按 3.0 方向、车型、标记、关键词筛", () => {
    const marked = new Map<number, CardMark>([[2, { card_id: 2 } as CardMark]]);
    const a = idea({ id: 1 });
    const b = idea({ id: 2, agent_direction: "身心关怀", title: "长途开车腰背酸痛", need: "长途开下来腰背酸痛，需要缓解",
      solutions: [{ text: "按驾驶时长调整腰托" }], vehicles: [{ series_id: 8, name: "迈巴赫S级", reviews: 1 }] });
    const s = DEFAULT_IDEA_LIST;
    expect([a, b].filter((c) => matchesIdea(c, { ...s, dir: "身心关怀" }, marked)).map((c) => c.id)).toEqual([2]);
    expect([a, b].filter((c) => matchesIdea(c, { ...s, veh: [7] }, marked)).map((c) => c.id)).toEqual([1]);
    expect([a, b].filter((c) => matchesIdea(c, { ...s, marked: "marked" }, marked)).map((c) => c.id)).toEqual([2]);
    expect([a, b].filter((c) => matchesIdea(c, { ...s, marked: "unmarked" }, marked)).map((c) => c.id)).toEqual([1]);
    // 关键词搜标题、用户需求、解法，空格分隔要同时包含
    expect([a, b].filter((c) => matchesIdea(c, { ...s, q: "腰托" }, marked)).map((c) => c.id)).toEqual([2]);
    expect([a, b].filter((c) => matchesIdea(c, { ...s, q: "代驾 后备箱" }, marked)).map((c) => c.id)).toEqual([1]);
    expect([a, b].filter((c) => matchesIdea(c, { ...s, q: "代驾 腰" }, marked))).toEqual([]);
    expect(ideaDirection(idea({ agent_direction: null }))).toBe("待定");
  });

  it("按 10 个用车场景分组：工作、家庭、个人在前，通用最后；组内有故事的在前，再按车主数", () => {
    const ideas = [
      idea({ id: 1, short_no: 1, scene: GENERAL_SCENE, owner_count: 10, evidence_level: "clue" }),
      idea({ id: 2, short_no: 2, scene: "家庭 - 中长途出游", owner_count: 1 }),
      idea({ id: 3, short_no: 3, scene: "工作 - 休闲商务社交", owner_count: 1, evidence_level: "clue" }),
      idea({ id: 4, short_no: 4, scene: "工作 - 休闲商务社交", owner_count: 1, evidence_level: "story" }),
      idea({ id: 5, short_no: 5, scene: "工作 - 休闲商务社交", owner_count: 3, evidence_level: "story" }),
    ];
    const groups = groupIdeas(ideas, ORDER);
    expect(groups.map((g) => g.scene)).toEqual(["工作 - 休闲商务社交", "家庭 - 中长途出游", GENERAL_SCENE]);
    expect(groups[0].ideas.map((c) => c.id)).toEqual([5, 4, 3]);
  });

  it("场景目录：四组按场景库顺序，0 条的场景也列出来，组名后是合计", () => {
    const dir = sceneDirectory(ORDER, new Map([["工作 - 工作代步", 6], ["个人 - 车内独处", 3], [GENERAL_SCENE, 109]]));
    expect(dir.map((g) => [g.domain, g.count])).toEqual([["工作", 6], ["家庭", 0], ["个人", 3], ["通用", 109]]);
    expect(dir[0].scenes.map((s) => [s.label, s.count])).toEqual([["工作代步", 6], ["休闲商务社交", 0], ["正式商务接送", 0]]);
    expect(dir[0].scenes[0].scene).toBe("工作 - 工作代步");
    expect(dir[3].scenes).toEqual([{ scene: GENERAL_SCENE, label: GENERAL_SCENE, count: 109 }]);
  });
});
