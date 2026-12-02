/**
 * Idea 页（PLAN §7.11 v4.15）：筛选写进链接，10 个用车场景分组、组内排序。
 * 例：/studies/12/ideas?dir=身心关怀&veh=101&mark=marked&q=后备箱
 */

import type { CardFace, CardMark } from "../api/types";
import { GENERAL_SCENE } from "./grouping";
import { matchesPlatform, type PlatformFilter } from "./platforms";
import { idList } from "./urlState";

export const AGENT_DIRECTIONS = [
  "日常陪伴", "身心关怀", "出游探索", "亲子关怀", "工作事务", "座舱空间服务", "安全守护", "用车服务", "待定",
];

export interface IdeaListState {
  /** 3.0 方向；空 = 全部 */
  dir: string | null;
  veh: number[];
  plat: PlatformFilter | null;
  marked: "marked" | "unmarked" | null;
  /** 关键词：标题、用户需求、解法，空格分隔表示同时包含 */
  q: string;
  /** 合并查看：合并了哪几个研究，只看其中哪几个 */
  studies: number[];
  study: number[];
}

export const DEFAULT_IDEA_LIST: IdeaListState = {
  dir: null, veh: [], plat: null, marked: null, q: "", studies: [], study: [],
};

function int(value: string): number | null {
  return /^\d+$/.test(value) ? Number(value) : null;
}

export function parseIdeaList(sp: URLSearchParams): IdeaListState {
  const dir = sp.get("dir");
  const marked = sp.get("mark");
  const plat = sp.get("plat");
  const studies = idList(sp.get("studies"));
  return {
    dir: dir && AGENT_DIRECTIONS.includes(dir) ? dir : null,
    veh: sp.getAll("veh").map(int).filter((v): v is number => v !== null),
    plat: plat === "xhs" || plat === "ah" ? plat : null,
    marked: marked === "marked" || marked === "unmarked" ? marked : null,
    q: (sp.get("q") ?? "").slice(0, 100),
    studies,
    study: sp.getAll("st").map(int).filter((v): v is number => v !== null && studies.includes(v)),
  };
}

export function ideaListSearch(state: IdeaListState): string {
  const sp = new URLSearchParams();
  if (state.studies.length) sp.set("studies", state.studies.join(","));
  for (const v of state.study) sp.append("st", String(v));
  if (state.dir) sp.set("dir", state.dir);
  for (const v of state.veh) sp.append("veh", String(v));
  if (state.plat) sp.set("plat", state.plat);
  if (state.marked) sp.set("mark", state.marked);
  if (state.q.trim()) sp.set("q", state.q.trim());
  const s = sp.toString();
  return s ? `?${s}` : "";
}

export function ideaDirection(c: CardFace): string {
  return c.agent_direction || "待定";
}

export function matchesIdea(c: CardFace, s: IdeaListState, marked: Map<number, CardMark>): boolean {
  if (s.dir && ideaDirection(c) !== s.dir) return false;
  if (s.veh.length && !c.vehicles.some((v) => s.veh.includes(v.series_id))) return false;
  if (s.marked && marked.has(c.id) !== (s.marked === "marked")) return false;
  if (s.study.length && !s.study.includes(c.study_id ?? -1)) return false;
  if (!matchesPlatform(c.sources, s.plat)) return false;
  const terms = s.q.toLowerCase().split(/\s+/).filter(Boolean);
  if (terms.length) {
    const text = [c.title, c.need ?? "", ...(c.solutions ?? []).map((x) => x.text)].join(" ").toLowerCase();
    if (!terms.every((t) => text.includes(t))) return false;
  }
  return true;
}

export interface SceneGroup {
  scene: string;
  ideas: CardFace[];
}

/** 组内顺序：有故事的在前，再按车主数从多到少；合并查看时同样排，车主数一样按研究、编号。 */
export function byEvidence(a: CardFace, b: CardFace): number {
  const story = (c: CardFace) => (c.evidence_level === "story" ? 0 : 1);
  return story(a) - story(b) || b.owner_count - a.owner_count || (a.study_id ?? 0) - (b.study_id ?? 0) || a.short_no - b.short_no;
}

/** 按 10 个用车场景分组：顺序同 sceneOrder（工作、家庭、个人在前，通用最后），没有 idea 的场景不出现。 */
export function groupIdeas(ideas: CardFace[], sceneOrder: string[]): SceneGroup[] {
  const by = new Map<string, CardFace[]>();
  for (const c of ideas) {
    const list = by.get(c.scene) ?? [];
    list.push(c);
    by.set(c.scene, list);
  }
  const rank = (s: string) => {
    const i = sceneOrder.indexOf(s);
    return i < 0 ? sceneOrder.length : i;
  };
  return [...by.entries()]
    .sort(([a], [b]) => rank(a) - rank(b) || a.localeCompare(b, "zh"))
    .map(([scene, list]) => ({ scene, ideas: [...list].sort(byEvidence) }));
}

/** 场景目录（v4.16）：四组（工作 / 家庭 / 个人 / 通用），每组下面是具体场景和条数，0 条的也列出来。
 *  只是把「工作 - 工作代步」显示成「工作」下的「工作代步」，scene 照抄场景库原字符串。 */
export interface DirectoryGroup {
  domain: string;
  count: number;
  scenes: { scene: string; label: string; count: number }[];
}

/** 「工作 - 工作代步」→ 工作 / 工作代步；通用 / 特殊场景的定位是「通用」，名字照旧。 */
export function splitScene(scene: string): { domain: string; label: string } {
  if (scene === GENERAL_SCENE || !scene.includes(" - ")) return { domain: "通用", label: scene };
  return { domain: scene.split(" - ", 1)[0].trim(), label: scene.slice(scene.indexOf(" - ") + 3).trim() };
}

export function sceneDirectory(sceneOrder: string[], counts: Map<string, number>): DirectoryGroup[] {
  const groups: DirectoryGroup[] = [];
  const scenes = [...sceneOrder, ...[...counts.keys()].filter((s) => !sceneOrder.includes(s))];
  for (const scene of scenes) {
    const { domain, label } = splitScene(scene);
    let g = groups.find((x) => x.domain === domain);
    if (!g) {
      g = { domain, count: 0, scenes: [] };
      groups.push(g);
    }
    const n = counts.get(scene) ?? 0;
    g.count += n;
    g.scenes.push({ scene, label, count: n });
  }
  return groups;
}
