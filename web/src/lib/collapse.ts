/**
 * 场景卡分组的收起状态（PLAN §7.3 v4.7）：按研究（合并查看时按那一组研究）+ 分组方式分别记，存在 sessionStorage 里，
 * 进卡片详情再返回时保持不变；关掉标签页后回到默认的全部展开。
 */

import { useCallback, useState } from "react";

function storageKey(studyId: number | string, group: string): string {
  return `r2s:collapsed:${studyId}:${group}`;
}

export function readCollapsed(studyId: number | string, group: string): Set<string> {
  try {
    const raw = sessionStorage.getItem(storageKey(studyId, group));
    const list = raw ? JSON.parse(raw) : [];
    return new Set(Array.isArray(list) ? list.filter((x) => typeof x === "string") : []);
  } catch {
    return new Set();
  }
}

function write(studyId: number | string, group: string, keys: Set<string>): void {
  try {
    if (keys.size) sessionStorage.setItem(storageKey(studyId, group), JSON.stringify([...keys]));
    else sessionStorage.removeItem(storageKey(studyId, group));
  } catch {
    // 存不了（隐私模式等）就只在本页有效
  }
}

export function useCollapsed(studyId: number | string, group: string) {
  const [state, setState] = useState(() => ({ group, keys: readCollapsed(studyId, group) }));
  // 换了分组方式就读那个分组方式自己的记录
  const keys = state.group === group ? state.keys : readCollapsed(studyId, group);
  if (state.group !== group) setState({ group, keys });

  const set = useCallback(
    (next: Set<string>) => {
      write(studyId, group, next);
      setState({ group, keys: next });
    },
    [studyId, group],
  );

  const toggle = useCallback(
    (key: string) => {
      const next = new Set(keys);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      set(next);
    },
    [keys, set],
  );

  return {
    collapsed: keys,
    toggle,
    collapseAll: (all: string[]) => set(new Set(all)),
    expandAll: () => set(new Set()),
  };
}

/** 记在本标签页里的一个值（合并查看「再显示 60 张」展开到哪了，v4.14）：进详情再返回时还在。 */
function readSession<T>(key: string, fallback: T): T {
  try {
    const raw = sessionStorage.getItem(key);
    return raw === null ? fallback : (JSON.parse(raw) as T);
  } catch {
    return fallback;
  }
}

export function useSessionValue<T>(key: string, fallback: T): [T, (next: T) => void] {
  const [state, setState] = useState(() => ({ key, value: readSession(key, fallback) }));
  // 换了键（换了一组研究）就读那个键自己的记录
  const value = state.key === key ? state.value : readSession(key, fallback);
  if (state.key !== key) setState({ key, value });
  const set = useCallback(
    (next: T) => {
      try {
        sessionStorage.setItem(key, JSON.stringify(next));
      } catch {
        // 存不了就只在本页有效
      }
      setState({ key, value: next });
    },
    [key],
  );
  return [value, set];
}
