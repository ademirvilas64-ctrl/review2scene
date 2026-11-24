/**
 * 记在这台浏览器上的界面偏好（v4.14）：详情页各区块展开没有、卡面摘要还是完整、分布图展开没有……
 * 存在 localStorage，换一张卡、刷新、下次打开都还是这样；存不了（隐私模式等）就只在本页有效。
 */

import { useCallback, useState } from "react";

const PREFIX = "r2s:pref:";

export function readPref<T>(key: string, fallback: T): T {
  try {
    const raw = localStorage.getItem(PREFIX + key);
    return raw === null ? fallback : (JSON.parse(raw) as T);
  } catch {
    return fallback;
  }
}

export function writePref<T>(key: string, value: T): void {
  try {
    localStorage.setItem(PREFIX + key, JSON.stringify(value));
  } catch {
    // 存不了就只在本页有效
  }
}

export function usePref<T>(key: string, fallback: T): [T, (value: T) => void] {
  const [value, setValue] = useState<T>(() => readPref(key, fallback));
  const set = useCallback(
    (next: T) => {
      writePref(key, next);
      setValue(next);
    },
    [key],
  );
  return [value, set];
}
