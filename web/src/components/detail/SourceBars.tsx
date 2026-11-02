import type { VehicleCount } from "../../api/types";

/** 来源分布：按车型的条形图，点击即按车型筛选口碑（PLAN §7.4）。 */
export default function SourceBars({
  vehicles,
  active,
  onPick,
}: {
  vehicles: VehicleCount[];
  active: number | null;
  onPick: (seriesId: number) => void;
}) {
  const max = Math.max(1, ...vehicles.map((v) => v.reviews));
  return (
    <div className="source-bars">
      <h3>来源</h3>
      {vehicles.map((v) => (
        <button
          type="button"
          key={v.series_id}
          className={`src-row${active === v.series_id ? " on" : ""}`}
          onClick={() => onPick(v.series_id)}
          title={`只看${v.name}的口碑`}
        >
          <span className="src-bar">
            <span style={{ width: `${(v.reviews / max) * 100}%` }} />
          </span>
          <span className="src-name">{v.name}</span>
          <span className="src-num">{v.reviews}</span>
        </button>
      ))}
    </div>
  );
}
