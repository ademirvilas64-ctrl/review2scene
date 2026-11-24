import { useLayoutEffect } from "react";
import { useLocation } from "react-router";

/**
 * 换页面时从顶部开始（v4.14）：以前单页应用里点进详情会停在列表滚到的位置。
 * 只看路径，查询串变了（筛选、详情页切页签）不动；要回到原来位置的列表页自己恢复（useScrollMemory）。
 */
export default function ScrollManager() {
  const { pathname } = useLocation();
  useLayoutEffect(() => {
    window.scrollTo(0, 0);
  }, [pathname]);
  return null;
}
