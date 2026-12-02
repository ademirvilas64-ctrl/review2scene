/**
 * 列表返回位置恢复（PLAN §7.3 v4.14）。
 *
 * - 离开列表时记下两样：滚到哪（y）、屏幕上方是哪张卡（anchor，以及它离窗口顶部多远）。按「页面 + 查询串」
 *   记在本标签页的 sessionStorage 里；滚动时随手记，离开那一刻再记一次（在 DOM 还没换掉之前）。
 * - 回到列表时恢复：浏览器后退前进、刷新（导航类型是 POP），或者详情页的「返回」（带 restoreScroll）。
 *   等卡片画出来以后按那张卡对齐，不按像素——中间别人标记了卡、数据刷新了，也回到同一张卡附近。
 * - 在详情里翻过上一张 / 下一张的：详情页记下最后看的那张（lastCard）。它和当初点进去的那张（entered）
 *   不一样时，先回到原来的位置，再把它挪进屏幕、闪一下；它在收起的分组里或被筛掉了，就停在原来的位置。
 * - 别的方式进来（点导航、页签）从顶部开始，见 ScrollManager。
 */

import { useEffect, useLayoutEffect, useRef } from "react";
import { useLocation, useNavigationType } from "react-router";
import { withoutDrawer } from "./drawer";

export interface SavedScroll {
  y: number;
  anchor: string | null;
  offset: number;
  /** 从哪张卡点进详情的 */
  entered?: string | null;
}

const SCROLL_PREFIX = "r2s:scroll:";
const LAST_PREFIX = "r2s:lastcard:";
/** 屏幕上方「被挡住」的高度：卡片露出不到这么多就不算在屏幕上方 */
const TOP_GAP = 60;

function read<T>(key: string): T | null {
  try {
    const raw = sessionStorage.getItem(key);
    return raw ? (JSON.parse(raw) as T) : null;
  } catch {
    return null;
  }
}

function write(key: string, value: unknown): void {
  try {
    sessionStorage.setItem(key, JSON.stringify(value));
  } catch {
    // 存不了就不恢复
  }
}

/** 详情页调用：记下这张卡是从哪个列表来的、现在看的是哪张。 */
export function rememberLastCard(listPath: string, cardNo: string): void {
  write(LAST_PREFIX + listPath, cardNo);
}

function findCard(no: string): HTMLElement | null {
  return document.querySelector<HTMLElement>(`[data-card="${CSS.escape(no)}"]`);
}

/** 现在的位置：y，以及屏幕上方第一张露出来的卡。 */
export function measure(anchors: boolean): SavedScroll {
  const y = window.scrollY;
  if (!anchors) return { y, anchor: null, offset: 0 };
  for (const el of document.querySelectorAll<HTMLElement>("[data-card]")) {
    const r = el.getBoundingClientRect();
    if (r.bottom > TOP_GAP && r.height > 0) return { y, anchor: el.dataset.card ?? null, offset: r.top };
  }
  return { y, anchor: null, offset: 0 };
}

export type RestoreHow = "last" | "anchor" | "y" | "none";

/**
 * 算回到哪：先按记下的那张卡（找不到按 y）回到原来的位置；最后看的那张卡和点进去的不一样时，
 * 它不在屏幕里就再挪一下把它露出来，并让它闪一下。docTop：卡片在整页里的上下沿，找不到返回 null。
 */
export function restoreTarget(
  saved: SavedScroll | null,
  lastCard: string | null,
  docTop: (no: string) => { top: number; bottom: number } | null,
  viewHeight: number,
): { y: number | null; flash: string | null; how: RestoreHow } {
  let y: number | null = null;
  let how: RestoreHow = "none";
  if (saved) {
    const anchor = saved.anchor ? docTop(saved.anchor) : null;
    y = anchor ? Math.max(0, anchor.top - saved.offset) : saved.y;
    how = anchor ? "anchor" : "y";
  }
  const last = lastCard && lastCard !== (saved?.entered ?? null) ? docTop(lastCard) : null;
  if (!last || !lastCard) return { y, flash: null, how };
  const at = y ?? 0;
  if (last.top - at < TOP_GAP || last.bottom - at > viewHeight) {
    const offset = saved?.anchor ? Math.max(saved.offset, TOP_GAP) : 120;
    y = Math.max(0, last.top - offset);
  }
  return { y, flash: lastCard, how: "last" };
}

/** 回到记下的位置；返回实际用的是哪种办法（走查用）。 */
export function restore(saved: SavedScroll | null, lastCard: string | null): RestoreHow {
  const target = restoreTarget(
    saved,
    lastCard,
    (no) => {
      const el = findCard(no);
      if (!el) return null;
      const r = el.getBoundingClientRect();
      return { top: r.top + window.scrollY, bottom: r.bottom + window.scrollY };
    },
    window.innerHeight,
  );
  if (target.y !== null) window.scrollTo(0, target.y);
  const el = target.flash ? findCard(target.flash) : null;
  if (el) {
    el.classList.remove("flash");
    void el.offsetWidth;
    el.classList.add("flash");
  }
  return target.how;
}

/**
 * 列表页调用。ready：内容已经画出来（数据到了）。anchors：页面上有 data-card 的卡片，按卡对齐。
 */
export function useScrollMemory(ready: boolean, anchors = false): void {
  const location = useLocation();
  const navType = useNavigationType();
  // Idea 抽屉开关、翻上一条下一条只改查询串里的抽屉部分，不算换了一个列表（v4.16）
  const rest = withoutDrawer(new URLSearchParams(location.search)).toString();
  const path = location.pathname + (rest ? `?${rest}` : "");
  const key = SCROLL_PREFIX + path;
  const wanted = useRef(
    navType === "POP" || Boolean((location.state as { restoreScroll?: boolean } | null)?.restoreScroll),
  );
  const done = useRef(false);

  // 记：滚动停下记一次；离开时（DOM 换掉之前，所以用 layout effect 的清理）再记一次
  useLayoutEffect(() => {
    let timer = 0;
    let entered: string | null = null;
    const save = () => write(key, { ...measure(anchors), entered });
    // 记下从哪张卡点进去的（点卡片里任何链接都算）
    const onClick = (e: MouseEvent) => {
      const el = (e.target as Element | null)?.closest?.("[data-card]") as HTMLElement | null;
      if (el) entered = el.dataset.card ?? null;
    };
    document.addEventListener("click", onClick, true);
    const onScroll = () => {
      if (!done.current) return; // 还没恢复（比如刚被 ScrollManager 滚回顶部），别把记下的位置盖掉
      window.clearTimeout(timer);
      timer = window.setTimeout(save, 120);
    };
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => {
      window.clearTimeout(timer);
      window.removeEventListener("scroll", onScroll);
      document.removeEventListener("click", onClick, true);
      if (done.current) save();
    };
  }, [key, anchors]);

  // 恢复：只在进来时做一次；等这一轮渲染做完（分组收起、「再显示」这些状态都画好了）再滚。
  // 用定时器不用 requestAnimationFrame：页面在后台标签里时动画帧会停，定时器照样走
  useEffect(() => {
    if (!ready || done.current) return;
    const listPath = path;
    const timer = window.setTimeout(() => {
      done.current = true;
      if (!wanted.current) return;
      const last = read<string>(LAST_PREFIX + listPath);
      sessionStorage.removeItem(LAST_PREFIX + listPath);
      restore(read<SavedScroll>(key), last);
    }, 30);
    return () => window.clearTimeout(timer);
  }, [ready, key, path]);
}
