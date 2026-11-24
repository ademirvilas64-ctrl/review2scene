/** 来源平台（PLAN §5.2 v4.13）：卡的来源构成、平台筛选。 */

import type { PlatformCount } from "../api/types";

export type PlatformFilter = "xhs" | "ah";

export const PLATFORM_FILTERS: { id: PlatformFilter; label: string }[] = [
  { id: "xhs", label: "有小红书证据" },
  { id: "ah", label: "只有汽车之家证据" },
];

export function hasXhs(sources: PlatformCount[] | undefined): boolean {
  return Boolean(sources?.some((s) => s.platform === "xiaohongshu"));
}

/** 「汽车之家 12 位 · 小红书 3 位」；只有汽车之家证据时不写（以前的研究卡面不变）。 */
export function sourcesText(sources: PlatformCount[] | undefined): string {
  if (!sources?.some((s) => s.platform !== "autohome")) return "";
  return sources.map((s) => `${s.name} ${s.owners} 位`).join(" · ");
}

export function matchesPlatform(sources: PlatformCount[] | undefined, filter: PlatformFilter | null): boolean {
  if (!filter) return true;
  return filter === "xhs" ? hasXhs(sources) : !hasXhs(sources);
}
