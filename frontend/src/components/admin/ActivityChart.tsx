import { useMemo, useState } from "react";
import { Table2 } from "lucide-react";
import type { DailyActivity } from "../../api/client";

type Props = { data: DailyActivity[] };

function niceStep(raw: number): number {
  if (raw <= 1) return 1;
  const magnitude = 10 ** Math.floor(Math.log10(raw));
  const normalized = raw / magnitude;
  const nice = normalized <= 1 ? 1 : normalized <= 2 ? 2 : normalized <= 5 ? 5 : 10;
  return nice * magnitude;
}

const dayLabel = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString(undefined, { weekday: "short" });
const fullDay = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString(undefined, { weekday: "long", month: "short", day: "numeric" });

export function ActivityChart({ data }: Props) {
  const [active, setActive] = useState<number | null>(null);
  const [showTable, setShowTable] = useState(false);

  const { ticks, top } = useMemo(() => {
    const max = Math.max(0, ...data.map((day) => day.success + day.failed));
    const step = niceStep(Math.max(1, max) / 3);
    const ceiling = Math.max(step, Math.ceil(Math.max(1, max) / step) * step);
    const values: number[] = [];
    for (let value = 0; value <= ceiling; value += step) values.push(value);
    return { ticks: values, top: ceiling };
  }, [data]);

  const total = data.reduce((sum, day) => sum + day.success + day.failed, 0);

  return (
    <figure className="activity-chart">
      <div className="chart-header">
        <div className="chart-legend" aria-label="Legend">
          <span><i className="swatch swatch-success" /> Successful</span>
          <span><i className="swatch swatch-failed" /> Failed</span>
        </div>
        <button type="button" className={showTable ? "chart-toggle active" : "chart-toggle"} onClick={() => setShowTable((value) => !value)} aria-pressed={showTable}>
          <Table2 size={14} /> Table
        </button>
      </div>

      {showTable ? (
        <table className="chart-table">
          <caption className="sr-only">Authentication attempts per day, last 7 days</caption>
          <thead><tr><th scope="col">Day</th><th scope="col">Successful</th><th scope="col">Failed</th><th scope="col">Total</th></tr></thead>
          <tbody>
            {data.map((day) => (
              <tr key={day.day}><th scope="row">{fullDay(day.day)}</th><td>{day.success}</td><td>{day.failed}</td><td>{day.success + day.failed}</td></tr>
            ))}
          </tbody>
        </table>
      ) : (
        <div className="chart-body">
          <div className="chart-plot" role="list" aria-label={`Authentication attempts per day, ${total} in the last 7 days`}>
            {ticks.map((tick) => (
              <div key={tick} className="chart-grid" style={{ bottom: `${(tick / top) * 100}%` }}>
                <span>{tick.toLocaleString()}</span>
              </div>
            ))}
            <div className="chart-columns">
              {data.map((day, index) => {
                const sum = day.success + day.failed;
                return (
                  <div
                    key={day.day}
                    role="listitem"
                    tabIndex={0}
                    className="chart-slot"
                    aria-label={`${fullDay(day.day)}: ${day.success} successful, ${day.failed} failed`}
                    onMouseEnter={() => setActive(index)}
                    onMouseLeave={() => setActive(null)}
                    onFocus={() => setActive(index)}
                    onBlur={() => setActive(null)}
                  >
                    <div className="chart-stack" style={{ height: `${(sum / top) * 100}%` }}>
                      {day.failed > 0 && <span className="segment segment-failed" style={{ flexGrow: day.failed }} />}
                      {day.success > 0 && <span className="segment segment-success" style={{ flexGrow: day.success }} />}
                    </div>
                    {active === index && (
                      <div className="chart-tooltip" role="tooltip">
                        <strong>{fullDay(day.day)}</strong>
                        <span><i className="swatch swatch-success" /> Successful <b>{day.success}</b></span>
                        <span><i className="swatch swatch-failed" /> Failed <b>{day.failed}</b></span>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          </div>
          <div className="chart-axis" aria-hidden="true">
            {data.map((day) => <span key={day.day}>{dayLabel(day.day)}</span>)}
          </div>
        </div>
      )}
    </figure>
  );
}
