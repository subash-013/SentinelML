import { useState, type ReactNode } from "react";
import { fmtPercent } from "../lib/format";
import type { ProjectSummary, SystemStatus } from "../lib/types";

type Tone = "error" | "warning" | "info";

interface BannerSpec {
  id: string;
  tone: Tone;
  content: ReactNode;
  dismissible: boolean;
}

interface Props {
  summary: ProjectSummary;
  system?: SystemStatus;
  actionError: string | null;
  onDismissActionError: () => void;
  onShowModels: () => void;
}

function projectBanners(summary: ProjectSummary, system: SystemStatus | undefined, onShowModels: () => void): BannerSpec[] {
  const { project } = summary;
  const banners: BannerSpec[] = [];
  if (project.status === "failed") {
    banners.push({ id: "failed", tone: "error", dismissible: false, content: <>Project failed: {project.status_reason ?? "no reason recorded"}</> });
  }
  if (project.status === "draft") {
    banners.push({
      id: "draft",
      tone: "info",
      dismissible: false,
      content: <>Setting up: {project.status_reason ?? "preparing the reference baseline"}. This page updates automatically.</>,
    });
  }
  if (project.status === "paused") {
    banners.push({ id: "paused", tone: "info", dismissible: false, content: <>Monitoring is paused. Incoming events are still stored and analysed after you resume.</> });
  }
  if (summary.scheduler.last_error) {
    banners.push({ id: `scheduler:${summary.scheduler.last_error}`, tone: "error", dismissible: true, content: <>Monitoring job failed: {summary.scheduler.last_error}</> });
  }
  if (summary.pending_approval !== null) {
    banners.push({
      id: `approval:${summary.pending_approval}`,
      tone: "warning",
      dismissible: true,
      content: (
        <>
          v{summary.pending_approval} is ready for approval.{" "}
          <button className="btn btn-ghost btn-sm" onClick={onShowModels}>
            Review in Models
          </button>
        </>
      ),
    });
  }
  if (summary.awaiting_deployment !== null) {
    banners.push({
      id: `deployment:${summary.awaiting_deployment}`,
      tone: "info",
      dismissible: true,
      content: <>v{summary.awaiting_deployment} approved; waiting for the model service to deploy it.</>,
    });
  }
  const storage = summary.events.storage;
  if (storage.full) {
    banners.push({ id: "storage-full", tone: "error", dismissible: false, content: <>Storage cap reached: new events are refused until retention frees space.</> });
  } else if (storage.warning) {
    banners.push({ id: "storage-warning", tone: "warning", dismissible: true, content: <>Storage is {fmtPercent(storage.used_share, 0)} full. Events are refused at the cap.</> });
  }
  if (system && project.has_model && !system.sandbox.available) {
    banners.push({
      id: "sandbox",
      tone: "warning",
      dismissible: true,
      content: <>Sandbox unavailable: retraining and prediction generation cannot run. {system.sandbox.detail}</>,
    });
  }
  if (system && project.has_model && !system.mlflow.ready) {
    banners.push({ id: "mlflow", tone: "warning", dismissible: true, content: <>MLflow is not ready{system.mlflow.error ? `: ${system.mlflow.error}` : ""}.</> });
  }
  return banners;
}

export default function Banners({ summary, system, actionError, onDismissActionError, onShowModels }: Props) {
  const [dismissed, setDismissed] = useState<Set<string>>(new Set());
  const banners = projectBanners(summary, system, onShowModels).filter((banner) => !dismissed.has(banner.id));
  if (actionError) banners.unshift({ id: "action", tone: "error", dismissible: true, content: actionError });
  if (banners.length === 0) return null;
  const dismiss = (id: string) => {
    if (id === "action") onDismissActionError();
    else setDismissed((current) => new Set(current).add(id));
  };
  return (
    <div className="banners">
      {banners.map((banner) => (
        <div key={banner.id} className={`banner banner-${banner.tone}`} role={banner.tone === "error" ? "alert" : "status"}>
          <span className="banner-text">{banner.content}</span>
          {banner.dismissible && (
            <button className="icon-btn" onClick={() => dismiss(banner.id)} aria-label="Dismiss">
              ✕
            </button>
          )}
        </div>
      ))}
    </div>
  );
}
