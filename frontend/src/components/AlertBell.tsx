import { useCriticalAlerts } from "../lib/alerts";
import { errorMessage } from "../lib/api";

export default function AlertBell({ onOpen }: { onOpen: () => void }) {
  const alerts = useCriticalAlerts();
  const unread = alerts.data?.pages[0]?.unread;

  return (
    <div className="alerts-wrapper">
      <a
        className="alert-bell"
        href="/alerts"
        aria-label={`Critical alerts${unread === undefined ? "" : `, ${unread} unviewed`}${alerts.isError ? ", updates unavailable" : ""}`}
        title={alerts.isError ? `Cannot update alert count: ${errorMessage(alerts.error)}. Open alerts.` : "Open critical alerts"}
        onClick={(event) => {
          if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
          event.preventDefault();
          onOpen();
        }}
      >
        <svg aria-hidden="true" width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
          <path d="M18 8a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9" />
          <path d="M10 21h4" />
        </svg>
        {unread !== undefined && unread > 0 && <span className="alert-count">{unread > 99 ? "99+" : unread}</span>}
        {alerts.isError && <span className="alert-error-dot" aria-hidden="true">!</span>}
      </a>
    </div>
  );
}
