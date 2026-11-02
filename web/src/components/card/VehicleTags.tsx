import type { VehicleCount } from "../../api/types";

/**
 * 来源车型：有几款标几款，按条数降序。超过 limit 款时显示前几款加"+N"，悬停展开全部（PLAN §7.2）。
 * 点车型标签打开这张卡的口碑页签，只看该车型。
 */
export default function VehicleTags({
  vehicles,
  limit = 4,
  onPick,
}: {
  vehicles: VehicleCount[];
  limit?: number;
  onPick?: (seriesId: number) => void;
}) {
  const shown = vehicles.slice(0, limit);
  const rest = vehicles.slice(limit);
  return (
    <span className="vehicle-tags">
      {shown.map((v) => (
        <button
          type="button"
          key={v.series_id}
          className="vehicle-tag"
          onClick={(e) => {
            e.preventDefault();
            e.stopPropagation();
            onPick?.(v.series_id);
          }}
          title={`只看${v.name}的口碑`}
        >
          {v.name} <b>{v.reviews}</b>
        </button>
      ))}
      {rest.length > 0 && (
        <span className="vehicle-more" tabIndex={0} title={rest.map((v) => `${v.name} ${v.reviews}`).join("\n")}>
          +{rest.length}
          <span className="vehicle-more-pop" role="tooltip">
            {rest.map((v) => (
              <button
                type="button"
                key={v.series_id}
                className="vehicle-tag"
                onClick={(e) => {
                  e.preventDefault();
                  e.stopPropagation();
                  onPick?.(v.series_id);
                }}
              >
                {v.name} <b>{v.reviews}</b>
              </button>
            ))}
          </span>
        </span>
      )}
    </span>
  );
}
