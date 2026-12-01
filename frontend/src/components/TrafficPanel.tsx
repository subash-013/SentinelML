import { useQuery } from "@tanstack/react-query";
import { api, errorMessage } from "../lib/api";
import { fmtCount, fmtTime } from "../lib/format";
import Chart, { PALETTE } from "./Chart";
import { Dot, Empty, ErrorNote } from "./ui";

export default function TrafficPanel({ projectId, pollMs }: { projectId: number; pollMs: number | false }) {
  const query = useQuery({
    queryKey: ["project", projectId, "traffic"],
    queryFn: () => api.traffic(projectId),
    refetchInterval: pollMs,
    refetchIntervalInBackground: true,
  });
  const traffic = query.data;
  const paused = pollMs === false;
  const status = query.isError ? "Unavailable" : !traffic ? "Loading" : paused ? "Refresh paused" :
    traffic.receiving ? "Receiving" : traffic.last_received_at ? "Idle" : "No traffic yet";
  const active = !query.isError && !paused && traffic?.receiving;

  return (
    <section className="section traffic-panel" aria-label="Project traffic">
      <div className="traffic-heading">
        <h2>Live traffic</h2>
        <span className="traffic-status" role="status"><Dot color={active ? "#22c55e" : "#8493ad"} pulse={!!active} />{status}</span>
      </div>
      <p className="note">Last 60 minutes · events/min</p>
      {query.isError && <>
        <ErrorNote error={`Cannot load traffic: ${errorMessage(query.error)}`} />
        <button className="btn btn-ghost btn-sm" disabled={query.isFetching} onClick={() => query.refetch()}>Retry traffic</button>
      </>}
      {query.isPending && <Empty>Loading traffic…</Empty>}
      {traffic && <>
        <p className="traffic-total"><strong>{fmtCount(traffic.points.reduce((total, point) => total + point.events, 0))}</strong> events received</p>
        <div className="traffic-plot" role="img" aria-label="Area graph of prediction events received per minute over the last hour">
          <Chart
            height={250}
            data={[{
              type: "scatter", mode: "lines", name: "Events received",
              x: traffic.points.map((point) => fmtTime(point.timestamp)),
              y: traffic.points.map((point) => point.events),
              fill: "tozeroy", fillcolor: "rgba(56,189,248,0.18)",
              line: { color: PALETTE.blue, width: 2 },
              hovertemplate: "%{x|%H:%M:%S}<br>%{y:,d} events/min<extra></extra>",
            }]}
            layout={{
              showlegend: false, margin: { l: 38, r: 8, t: 8, b: 35 },
              xaxis: { type: "date", tickformat: "%H:%M", nticks: 3, fixedrange: true,
                range: [fmtTime(traffic.start), fmtTime(traffic.end)] },
              yaxis: { rangemode: "tozero", fixedrange: true, nticks: 4, tickformat: "~s" },
            }}
          />
        </div>
        <div className="traffic-footnote">
          <p>Last event: {traffic.last_received_at ? fmtTime(traffic.last_received_at) : "None yet"}</p>
          <p className="muted">Receiving means an event arrived in the last 60 seconds.</p>
          <p className="muted">Updated {fmtTime(traffic.end)}{paused ? " · Auto refresh off" : ""}</p>
        </div>
      </>}
    </section>
  );
}
