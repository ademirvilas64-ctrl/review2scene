import { useEffect, useState } from "react";

/** 输入停下 ms 毫秒后才更新的值（车型搜索、研究记录搜索：打字时不一直发请求）。 */
export function useDebounced<T>(value: T, ms: number): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = window.setTimeout(() => setDebounced(value), ms);
    return () => window.clearTimeout(timer);
  }, [value, ms]);
  return debounced;
}
