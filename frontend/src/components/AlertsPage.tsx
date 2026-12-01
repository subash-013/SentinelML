import { useEffect } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ALERTS_QUERY_KEY, alertHref, useCriticalAlerts } from "../lib/alerts";
import { api, errorMessage } from "../lib/api";
import { fmtCount, fmtTime, humanize } from "../lib/format";
import type { CriticalAlert } from "../lib/types";
import { Empty, ErrorNote, KeyValues, Pill } from "./ui";

export default function AlertsPage({ onDashboard, onOpenAlert }: { onDashboard: () => void; onOpenAlert: (alert: CriticalAlert) => void }) {
  const queryClient = useQueryClient();
  const alerts = useCriticalAlerts();
  const refresh = () => queryClient.invalidateQueries({ queryKey: ALERTS_QUERY_KEY });
  const viewAll = useMutation({ mutationFn: api.viewAllAlerts, onSuccess: refresh });
  const busy = viewAll.isPending;
  const counts = alerts.data?.pages[0];
  const items = alerts.data?.pages.flatMap((page) => page.items) ?? [];
  const mutationError = viewAll.error;

  useEffect(() => {
    const previous = document.title;
    document.title = "Critical alerts | SentinelML";
    return () => { document.title = previous; };
  }, []);

  return (
      <main className="main" aria-label="Critical alerts">
        <div className="alerts-page">
          <a className="back-link" href="/" onClick={(event) => {
            if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
            event.preventDefault();
            onDashboard();
          }}>← Dashboard</a>
          <div className="page-heading">
            <div>
              <p className="eyebrow">ALERT CENTER</p>
              <h2>Critical alerts</h2>
              <p>Investigate critical events across all projects, including archived projects.</p>
            </div>
            <button className="btn btn-ghost" disabled={busy || !counts?.unread} onClick={() => viewAll.mutate()}>
              Mark all viewed
            </button>
          </div>

          <div className="alerts-summary">
            <div><span>Unviewed alerts</span><strong>{fmtCount(counts?.unread)}</strong></div>
            <div><span>Total critical alerts</span><strong>{fmtCount(counts?.total)}</strong></div>
            <p>Open an alert to inspect its batch and mark it viewed.<br />Newest first · Refreshes every 10 seconds. Viewed does not mean resolved.</p>
          </div>

          {alerts.isError && (
            <div className="alerts-query-error">
              <ErrorNote error={`Cannot update alerts: ${errorMessage(alerts.error)}`} />
              <button className="btn btn-ghost btn-sm" disabled={alerts.isFetching} onClick={() => alerts.refetch()}>Retry</button>
            </div>
          )}
          <ErrorNote error={mutationError ? `Cannot mark alerts viewed: ${errorMessage(mutationError)}` : null} />
          {alerts.isPending && <Empty>Loading critical alerts…</Empty>}
          {!alerts.isPending && !alerts.isError && items.length === 0 && <Empty>No critical alerts yet.</Empty>}

          <ul className="alerts-feed" aria-label="Alert history">
            {items.map((alert) => {
              const key = `${alert.project_id}-${alert.id}`;
              return (
                <li key={key}>
                  <a className="alert-card-link" href={alertHref(alert)}
                    aria-label={`Open ${alert.project_name}${alert.batch_number === null ? " history" : ` batch ${alert.batch_number}`}: ${alert.title}`}
                    onClick={(event) => {
                      if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
                      event.preventDefault();
                      onOpenAlert(alert);
                    }}>
                  <article className={`alert-card ${alert.viewed_at ? "" : "unviewed"}`} aria-labelledby={`alert-${key}`}>
                    <div className="alert-card-top">
                      <div><strong>{alert.project_name}</strong><span className="muted">Project #{alert.project_id}</span></div>
                      <Pill tone="red">Critical</Pill>
                    </div>
                    <h3 id={`alert-${key}`}>{alert.title}</h3>
                    <div className="alert-card-meta">
                      <time dateTime={alert.created_at}>{fmtTime(alert.created_at)}</time>
                      <span>{humanize(alert.kind)}</span>
                      <span>{alert.batch_number === null ? "No batch linked" : `Batch ${alert.batch_number}`}</span>
                    </div>
                    <div className="alert-card-details"><KeyValues values={alert.details} /></div>
                    <footer className="alert-card-footer">
                      <span className={alert.viewed_at ? "muted" : "alert-unviewed"}>
                        {alert.viewed_at ? `Viewed ${fmtTime(alert.viewed_at)}` : "Unviewed"}
                      </span>
                      <span className="link">{alert.batch_number === null ? "Open project history →" : "Open batch metrics →"}</span>
                    </footer>
                  </article>
                  </a>
                </li>
              );
            })}
          </ul>
          {counts && counts.total > 0 && <p className="note">Showing {fmtCount(items.length)} of {fmtCount(counts.total)} alerts</p>}
          {alerts.hasNextPage && (
            <button className="btn btn-ghost alert-load-more" disabled={alerts.isFetchingNextPage} onClick={() => alerts.fetchNextPage()}>
              {alerts.isFetchingNextPage ? "Loading…" : "Load older alerts"}
            </button>
          )}
        </div>
      </main>
  );
}
