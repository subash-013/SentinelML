import type { SystemStatus } from "../lib/types";
import { BrandMark } from "./LoginScreen";
import { Dot } from "./ui";
import AlertBell from "./AlertBell";

interface SignedInProps {
  username: string;
  system?: SystemStatus;
  onSignOut: () => void;
  onOpenAlerts: () => void;
  loading?: false;
}

type Props = (SignedInProps | { loading: true }) & { onHome: () => void };

function SystemIndicators({ system }: { system: SystemStatus }) {
  const busyWorkers = system.scheduler.running.length;
  const queued = system.scheduler.queued.length;
  const disk = system.disk;
  return (
    <div className="indicators" aria-label="System status">
      <span className="indicator" title="Monitoring workers busy / available, and jobs waiting in the queue">
        Workers {busyWorkers}/{system.capacity.monitoring_workers}
        {queued > 0 && <span className="muted"> · {queued} queued</span>}
      </span>
      <span className="indicator" title={system.sandbox.detail || undefined}>
        <Dot color={system.sandbox.available ? "#22c55e" : "#ef4444"} />
        Sandbox {system.sandbox.available ? "available" : "unavailable"}
      </span>
      <span className="indicator" title={system.mlflow.error ?? undefined}>
        <Dot color={!system.mlflow.enabled ? "#94a3b8" : system.mlflow.ready ? "#22c55e" : "#f59e0b"} />
        MLflow {!system.mlflow.enabled ? "disabled" : system.mlflow.ready ? "ready" : "not ready"}
        {system.mlflow.ui_url && (
          <a className="link" href={system.mlflow.ui_url} target="_blank" rel="noopener noreferrer">
            Open MLflow ↗
          </a>
        )}
      </span>
      {disk.low && (
        <span className="indicator indicator-warn" title={disk.error ?? `Minimum ${disk.minimum_gb ?? "?"} GB`}>
          ⚠ Low disk{disk.free_gb !== undefined ? `: ${disk.free_gb} GB free` : ""}
        </span>
      )}
    </div>
  );
}

export default function Header(props: Props) {
  return (
    <header className="header">
      <div className="header-main">
        <a className="brand" href="/" aria-label="SentinelML home" onClick={(event) => {
          if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
          event.preventDefault();
          props.onHome();
        }}><BrandMark /><h1>SentinelML</h1></a>
        <span className="header-product">Monitor. Detect. Adapt.</span>
      </div>
      <div className="header-side">
        {props.loading ? <span className="header-loading" aria-hidden="true" /> : (
          <>
            {props.system && <SystemIndicators system={props.system} />}
            <AlertBell onOpen={props.onOpenAlerts} />
            <span className="user">
              {props.username}
              <button className="btn btn-ghost btn-sm" onClick={props.onSignOut}>
                Sign out
              </button>
            </span>
          </>
        )}
      </div>
    </header>
  );
}
