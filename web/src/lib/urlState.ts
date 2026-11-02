/**
 * 查看状态写进链接（PLAN §7.4、§10.4）：卡片 / 页签 / 节点 / 车型 / 口碑都能分享、能刷新。
 * 例：/studies/12/cards/R2S-12-05?tab=evidence&node=r1&veh=101&review=3088
 */

export type DetailTab = "card" | "evidence";
export type EvidenceView = "support" | "counter";

export interface DetailState {
  tab: DetailTab;
  view: EvidenceView;
  node: string | null;
  veh: number | null;
  review: number | null;
}

export const DEFAULT_DETAIL: DetailState = { tab: "card", view: "support", node: null, veh: null, review: null };

function int(value: string | null): number | null {
  if (!value || !/^\d+$/.test(value)) return null;
  return Number(value);
}

export function parseDetail(sp: URLSearchParams): DetailState {
  const node = sp.get("node");
  return {
    tab: sp.get("tab") === "evidence" ? "evidence" : "card",
    view: sp.get("view") === "counter" ? "counter" : "support",
    node: node && /^[a-z]+\d*$/.test(node) ? node : null,
    veh: int(sp.get("veh")),
    review: int(sp.get("review")),
  };
}

export function detailSearch(state: DetailState): string {
  const sp = new URLSearchParams();
  if (state.tab !== "card") sp.set("tab", state.tab);
  if (state.view !== "support") sp.set("view", state.view);
  if (state.node) sp.set("node", state.node);
  if (state.veh !== null) sp.set("veh", String(state.veh));
  if (state.review !== null) sp.set("review", String(state.review));
  const s = sp.toString();
  return s ? `?${s}` : "";
}

export type GroupBy = "theme" | "scene" | "value" | "product" | "vehicle" | "none";
export const GROUPS: { id: GroupBy; label: string }[] = [
  { id: "theme", label: "按主题" },
  { id: "scene", label: "按场景" },
  { id: "value", label: "按用户价值" },
  { id: "product", label: "按产品类别" },
  { id: "vehicle", label: "按车型" },
  { id: "none", label: "不分组" },
];

export interface ListState {
  polarity: string | null;
  relation: string | null;
  veh: number[];
  group: GroupBy;
  /** 只看某个主题（从主题总览跳过来时带上） */
  theme: string | null;
}

export const DEFAULT_LIST: ListState = { polarity: null, relation: null, veh: [], group: "theme", theme: null };
const POLARITIES = ["好评", "值得分享", "不满", "不及预期", "正向", "负向"];
const RELATIONS = ["新卡", "有相关", "补证据"];

export function parseList(sp: URLSearchParams): ListState {
  const group = sp.get("group") as GroupBy | null;
  const polarity = sp.get("type");
  const relation = sp.get("rel");
  return {
    polarity: polarity && POLARITIES.includes(polarity) ? polarity : null,
    relation: relation && RELATIONS.includes(relation) ? relation : null,
    veh: sp.getAll("veh").map(int).filter((v): v is number => v !== null),
    group: group && GROUPS.some((g) => g.id === group) ? group : "theme",
    theme: sp.get("theme") || null,
  };
}

export function listSearch(state: ListState): string {
  const sp = new URLSearchParams();
  if (state.polarity) sp.set("type", state.polarity);
  if (state.relation) sp.set("rel", state.relation);
  for (const v of state.veh) sp.append("veh", String(v));
  if (state.group !== "theme") sp.set("group", state.group);
  if (state.theme) sp.set("theme", state.theme);
  const s = sp.toString();
  return s ? `?${s}` : "";
}
