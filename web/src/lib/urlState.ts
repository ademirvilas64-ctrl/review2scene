/**
 * 查看状态写进链接（PLAN §7.4、§10.4）：卡片 / 页签 / 节点 / 车型 / 口碑都能分享、能刷新。
 * 例：/studies/12/cards/R2S-12-05?tab=evidence&node=r1&veh=101&review=3088
 */

export type DetailTab = "card" | "evidence";
/** support 支持 | counter 反向声音（场景卡）| evaluation 也支持这一点的评价（座舱 idea，v4.15） */
export type EvidenceView = "support" | "counter" | "evaluation";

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

/** studies=4,6,8：去重、保持顺序，乱填的丢掉。 */
import { type PlatformFilter } from "./platforms";

export function idList(value: string | null): number[] {
  const ids = (value ?? "").split(",").map((x) => int(x.trim())).filter((v): v is number => v !== null);
  return [...new Set(ids)];
}

export function parseDetail(sp: URLSearchParams): DetailState {
  const node = sp.get("node");
  return {
    tab: sp.get("tab") === "evidence" ? "evidence" : "card",
    view: sp.get("view") === "counter" ? "counter" : sp.get("view") === "evaluation" ? "evaluation" : "support",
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

/** 分组方式（PLAN §7.3 v4.10）：按场景（默认）→ 按需求类别（价值主题）→ 按主题 → 按产品类别 → 按车型 → 不分组。
 *  "value" 在 v4.10 前是按用户价值，之后是按需求类别（价值主题）。 */
export type GroupBy = "scene" | "value" | "theme" | "product" | "vehicle" | "none";
export const GROUPS: { id: GroupBy; label: string }[] = [
  { id: "scene", label: "按场景" },
  { id: "value", label: "按需求类别（价值主题）" },
  { id: "theme", label: "按主题" },
  { id: "product", label: "按产品类别" },
  { id: "vehicle", label: "按车型" },
  { id: "none", label: "不分组" },
];
const DEFAULT_GROUP: GroupBy = "scene";

export interface ListState {
  polarity: string | null;
  relation: string | null;
  veh: number[];
  group: GroupBy;
  /** 只看某个主题（从主题总览跳过来时带上） */
  theme: string | null;
  /** 只看某个需求类别（价值主题），从主题总览的需求类别汇总跳过来时带上 */
  need: string | null;
  /** 标记筛选（v4.12）：只看已标记 / 未标记的 */
  marked: "marked" | "unmarked" | null;
  /** 合并查看：合并了哪几个研究（studies=4,6,8） */
  studies: number[];
  /** 合并查看：只看其中某几个研究；空 = 全部 */
  study: number[];
  /** 平台（v4.13）：有小红书证据的卡 / 只有汽车之家证据的卡 */
  plat: PlatformFilter | null;
}

export const DEFAULT_LIST: ListState = {
  polarity: null, relation: null, veh: [], group: DEFAULT_GROUP, theme: null, need: null,
  marked: null, studies: [], study: [], plat: null,
};
const POLARITIES = ["好评", "值得分享", "不满", "不及预期", "正向", "负向"];
const RELATIONS = ["新卡", "有相关", "补证据"];

export function parseList(sp: URLSearchParams): ListState {
  const group = sp.get("group") as GroupBy | null;
  const polarity = sp.get("type");
  const relation = sp.get("rel");
  const marked = sp.get("mark");
  const studies = idList(sp.get("studies"));
  const plat = sp.get("plat");
  return {
    polarity: polarity && POLARITIES.includes(polarity) ? polarity : null,
    relation: relation && RELATIONS.includes(relation) ? relation : null,
    veh: sp.getAll("veh").map(int).filter((v): v is number => v !== null),
    group: group && GROUPS.some((g) => g.id === group) ? group : DEFAULT_GROUP,
    theme: sp.get("theme") || null,
    need: sp.get("need") || null,
    marked: marked === "marked" || marked === "unmarked" ? marked : null,
    studies,
    study: sp.getAll("st").map(int).filter((v): v is number => v !== null && studies.includes(v)),
    plat: plat === "xhs" || plat === "ah" ? plat : null,
  };
}

export function listSearch(state: ListState): string {
  const sp = new URLSearchParams();
  if (state.studies.length) sp.set("studies", state.studies.join(","));
  for (const v of state.study) sp.append("st", String(v));
  if (state.polarity) sp.set("type", state.polarity);
  if (state.relation) sp.set("rel", state.relation);
  for (const v of state.veh) sp.append("veh", String(v));
  if (state.group !== DEFAULT_GROUP) sp.set("group", state.group);
  if (state.theme) sp.set("theme", state.theme);
  if (state.need) sp.set("need", state.need);
  if (state.marked) sp.set("mark", state.marked);
  if (state.plat) sp.set("plat", state.plat);
  const s = sp.toString();
  return s ? `?${s}` : "";
}

/** 入库候选页的筛选和排序（PLAN §7.9 v4.12），都记在网址里。 */
export type CandidateSort = "marked" | "reviews" | "study" | "scene" | "vehicle";
export const CANDIDATE_SORTS: { id: CandidateSort; label: string }[] = [
  { id: "marked", label: "标记时间" },
  { id: "reviews", label: "口碑数" },
  { id: "study", label: "研究编号" },
  { id: "scene", label: "用车场景" },
  { id: "vehicle", label: "来源车型" },
];
const WINDOWS = ["today", "7", "30"];
const MARK_STATES = ["ok", "changed", "gone", "pending", "attention"];

export interface CandidateState {
  veh: number | null;
  study: number | null;
  scene: string | null;
  rel: string | null;
  /** 标记时间：today | 7 | 30；自己选了起止日期（since / until）时不用它 */
  t: string | null;
  since: string | null;
  until: string | null;
  /** 标记人：称呼，或 "#浏览器代号" */
  by: string | null;
  state: string | null;
  /** 只看还没导出过的 */
  fresh: boolean;
  sort: CandidateSort;
  /** 空 = 这一列的默认方向 */
  dir: "asc" | "desc" | null;
}

export const DEFAULT_CANDIDATES: CandidateState = {
  veh: null, study: null, scene: null, rel: null, t: null, since: null, until: null, by: null, state: null,
  fresh: false, sort: "marked", dir: null,
};

function day(value: string | null): string | null {
  return value && /^\d{4}-\d{2}-\d{2}$/.test(value) && !Number.isNaN(Date.parse(value)) ? value : null;
}

export function parseCandidates(sp: URLSearchParams): CandidateState {
  const since = day(sp.get("since"));
  const until = day(sp.get("until"));
  const t = sp.get("t");
  const rel = sp.get("rel");
  const state = sp.get("state");
  const sort = sp.get("sort") as CandidateSort | null;
  const dir = sp.get("dir");
  return {
    veh: int(sp.get("veh")),
    study: int(sp.get("study")),
    scene: sp.get("scene") || null,
    rel: rel && RELATIONS.includes(rel) ? rel : null,
    t: !since && !until && t && WINDOWS.includes(t) ? t : null,
    since,
    until,
    by: sp.get("by") || null,
    state: state && MARK_STATES.includes(state) ? state : null,
    fresh: sp.get("new") === "1",
    sort: sort && CANDIDATE_SORTS.some((s) => s.id === sort) ? sort : "marked",
    dir: dir === "asc" || dir === "desc" ? dir : null,
  };
}

/** 发给后端的查询串和网址上的一样。 */
export function candidateSearch(state: CandidateState): string {
  const sp = new URLSearchParams();
  if (state.veh !== null) sp.set("veh", String(state.veh));
  if (state.study !== null) sp.set("study", String(state.study));
  if (state.scene) sp.set("scene", state.scene);
  if (state.rel) sp.set("rel", state.rel);
  if (state.since) sp.set("since", state.since);
  if (state.until) sp.set("until", state.until);
  if (state.t && !state.since && !state.until) sp.set("t", state.t);
  if (state.by) sp.set("by", state.by);
  if (state.state) sp.set("state", state.state);
  if (state.fresh) sp.set("new", "1");
  if (state.sort !== "marked") sp.set("sort", state.sort);
  if (state.dir) sp.set("dir", state.dir);
  const s = sp.toString();
  return s ? `?${s}` : "";
}
