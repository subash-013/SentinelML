import { fireEvent, render, screen } from "@testing-library/react";
import { QueryClientProvider } from "@tanstack/react-query";
import { vi } from "vitest";
import { api } from "../lib/api";
import { createQueryClient } from "../lib/queryClient";
import { makeSummary, system } from "../test/fixtures";
import Workspace from "./Workspace";
import ApiKeyDialog from "./ApiKeyDialog";
import ProjectMetrics from "./ProjectMetrics";
import { fmtTime } from "../lib/format";

vi.mock("./ProjectDashboard", () => ({ default: () => <div>Project dashboard</div> }));

afterEach(() => vi.restoreAllMocks());
beforeEach(() => {
  vi.spyOn(api, "criticalAlerts").mockResolvedValue({ items: [], total: 0, unread: 0 });
  vi.spyOn(api, "slack").mockResolvedValue({ configured: false, pending: 0, failed: 0, total: 0, deliveries: [] });
});

it("shows projects first and opens and closes a dashboard", async () => {
  vi.spyOn(api, "projects").mockResolvedValue([makeSummary()]);
  vi.spyOn(api, "summary").mockResolvedValue(makeSummary());
  render(<QueryClientProvider client={createQueryClient()}><Workspace system={system} /></QueryClientProvider>);
  expect(await screen.findByText("Select a project to open its dashboard.")).toBeInTheDocument();
  expect(screen.queryByRole("complementary")).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: /New project/ })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Select project" })).not.toBeInTheDocument();
  expect(api.summary).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: /Income model/ }));
  expect(await screen.findByText("Project dashboard")).toBeInTheDocument();
  expect(screen.getByRole("complementary")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /New project/ })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /All projects/ }));
  expect(screen.getByText("Select a project to open its dashboard.")).toBeInTheDocument();
  expect(screen.queryByRole("complementary")).not.toBeInTheDocument();
});

it("offers project creation in the empty projects view", async () => {
  vi.spyOn(api, "projects").mockResolvedValue([]);
  render(<QueryClientProvider client={createQueryClient()}><Workspace system={system} /></QueryClientProvider>);
  expect(await screen.findByRole("button", { name: /Create project/ })).toBeEnabled();
  expect(screen.queryByRole("complementary")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /Create project/ }));
  expect(await screen.findByRole("dialog", { name: "New project" })).toBeInTheDocument();
});

it("shows the project ID with the one-time key", () => {
  render(<ApiKeyDialog revealed={{ projectId: 7, projectName: "Example", apiKey: "sml_test" }} onClose={() => {}} />);
  expect(screen.getByText("7")).toBeInTheDocument();
  expect(screen.getByText("sml_test")).toBeInTheDocument();
});

it("reports receiving events before the first batch", () => {
  const summary = makeSummary({ production_data: { status: "receiving", last_received_at: "2026-01-01T00:00:00Z", stale_after_hours: 24 } });
  render(<ProjectMetrics summary={summary} />);
  expect(screen.getByText("Recently received data")).toBeInTheDocument();
});

it("shows the latest rolling evaluation time, version and labelled window at project level", () => {
  const evaluated_at = "2026-01-01T00:00:00Z";
  const summary = makeSummary({ performance: {
    status: "warning", primary_metric: "accuracy", value: 0.81, baseline: 0.85,
    labelled_events: 2900, min_labels: 500, evaluated_at, model_version: 2, reason: null,
  } });
  render(<ProjectMetrics summary={summary} />);
  expect(screen.getByText("Latest rolling performance")).toBeInTheDocument();
  expect(screen.getByText(`Evaluated ${fmtTime(evaluated_at)} · v2`)).toBeInTheDocument();
  expect(screen.getByText("2,900 labelled (minimum 500)")).toBeInTheDocument();
  expect(screen.getByText("Updated when a batch is processed")).toBeInTheDocument();
});
