import { useCallback, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router";
import { useStudies } from "../api/queries";
import { useScrollMemory } from "../lib/scrollMemory";
import NewStudyPanel from "./home/NewStudyPanel";
import StudyLibrary from "./home/StudyLibrary";

/**
 * 首页（PLAN §10.3 v4.16）：上面发起新研究，下面研究库。原「发起研究」「研究记录」两页合到这里。
 * 网址：q 研究库搜索词，car 只看某款车（「研究过 N 次」点过来的），start 带进车型搜索框的词（旧的 /studies/new?q= 跳过来）。
 */
export default function Home() {
  const [sp, setSp] = useSearchParams();
  const { data, isLoading, error } = useStudies();
  const studies = useMemo(() => data ?? [], [data]);
  // 从一项研究「后退」回来时，研究库停在原来的位置
  useScrollMemory(!isLoading);
  const [seed, setSeed] = useState(() => ({ q: sp.get("start") ?? "", nonce: 0 }));
  const keyword = sp.get("q") ?? "";
  const carId = Number(sp.get("car")) || null;
  const car = useMemo(() => {
    if (!carId) return null;
    for (const s of studies) {
      const i = s.series_ids.indexOf(carId);
      if (i >= 0) return { id: carId, name: s.series[i] };
    }
    return { id: carId, name: `车型 ${carId}` };
  }, [carId, studies]);

  useEffect(() => {
    document.title = "场景找一找";
  }, []);

  const patch = useCallback(
    (changes: Record<string, string | null>) => {
      setSp((prev) => {
        const next = new URLSearchParams(prev);
        next.delete("start");
        for (const [k, v] of Object.entries(changes)) {
          if (v) next.set(k, v);
          else next.delete(k);
        }
        return next;
      }, { replace: true });
    },
    [setSp],
  );

  const onKeyword = useCallback((q: string) => patch({ q: q || null }), [patch]);

  function showCar(id: number) {
    patch({ car: String(id), q: null });
    requestAnimationFrame(() => document.getElementById("library")?.scrollIntoView({ behavior: "smooth", block: "start" }));
  }

  return (
    <main className="page home">
      <header className="home-head">
        <h1>场景找一找</h1>
        <p className="lead">输入一款车，从车主口碑里找出 10 个用车场景下的真实需求和座舱 idea。</p>
      </header>
      <NewStudyPanel studies={studies} seed={seed} onShowCar={showCar} />
      <StudyLibrary
        studies={studies}
        loading={isLoading}
        error={error ? (error as Error).message : null}
        keyword={keyword}
        onKeyword={onKeyword}
        car={car}
        onClearCar={() => patch({ car: null })}
        onStartWith={(q) => {
          patch({ q: null });
          setSeed((prev) => ({ q, nonce: prev.nonce + 1 }));
        }}
      />
    </main>
  );
}
