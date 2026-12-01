import { useState } from "react";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClientProvider } from "@tanstack/react-query";
import { api } from "../lib/api";
import { createQueryClient } from "../lib/queryClient";
import type { ActivityItem, ProjectSummary } from "../lib/types";
import { makeProject, makeSummary, system, traffic } from "../test/fixtures";
import ProjectDashboard from "./ProjectDashboard";
import Sidebar, { type ProjectSection } from "./Sidebar";

vi.mock("./Chart", () => ({
  default: () => null,
  PALETTE: { amber: "", red: "", blue: "", orange: "", green: "" },
  hLine: () => ({}), hLineLabel: () => ({}),
}));

const critical: ActivityItem = {
  id: 1, created_at: "2026-01-01T10:00:00Z", kind: "alert", severity: "critical",
  title: "Critical drift", batch_number: 3, details: {},
};

function Harness({ summary = makeSummary() }: { summary?: ProjectSummary }) {
  const [section, setSection] = useState<ProjectSection>("overview");
  return <>
    <Sidebar project={summary.project} active={section} onNavigate={setSection} failedDeliveries={2} />
    <ProjectDashboard summary={summary} system={system} section={section} onNavigate={setSection}
      autoRefresh={{ enabled: false, intervalSeconds: 5 }} onAutoRefreshChange={() => {}} pollMs={false}
      onApiKeyRevealed={() => {}} onDeleted={() => {}} />
  </>;
}

function renderDashboard(summary?: ProjectSummary) {
  const client = createQueryClient();
  client.setDefaultOptions({ queries: { retry: false } });
  return render(<QueryClientProvider client={client}><Harness summary={summary} /></QueryClientProvider>);
}

beforeEach(() => {
  vi.spyOn(api, "traffic").mockResolvedValue(traffic);
  vi.spyOn(api, "activity").mockResolvedValue([critical]);
  vi.spyOn(api, "batches").mockResolvedValue({ total: 0, items: [] });
  vi.spyOn(api, "globalCharts");
  vi.spyOn(api, "models").mockResolvedValue({ mlflow: null, production_alias: null, deployed_version: null,
    versions: [], retraining_requests: [], retraining_enabled: false, sandbox: { available: true, detail: "" } });
});
afterEach(() => vi.restoreAllMocks());

it("opens only the selected view and loads section data on demand", async () => {
  renderDashboard();
  const nav = screen.getByRole("navigation", { name: "Project navigation" });
  expect(within(nav).getByRole("button", { name: "Overview" })).toHaveAttribute("aria-current", "page");
  expect(await screen.findByText("Critical drift")).toBeInTheDocument();
  expect(api.globalCharts).not.toHaveBeenCalled();
  expect(api.models).not.toHaveBeenCalled();
  expect(api.batches).not.toHaveBeenCalled();
  expect(api.traffic).toHaveBeenCalledWith(1);
  fireEvent.click(within(nav).getByRole("button", { name: "Models" }));
  expect(screen.getByRole("heading", { name: "Models" })).toBeVisible();
  expect(screen.queryByText("Critical drift")).not.toBeInTheDocument();
  await waitFor(() => expect(api.models).toHaveBeenCalledWith(1));
  expect(within(nav).getByRole("button", { name: "Models" })).toHaveAttribute("aria-current", "page");
  expect(within(nav).getByRole("button", { name: "Slack notifications, 2 failed" })).toBeInTheDocument();
});

it("navigates from history to the selected batch and reports fetch failures", async () => {
  vi.spyOn(api, "batch").mockRejectedValue(new Error("Batch unavailable"));
  renderDashboard();
  fireEvent.click(screen.getByRole("button", { name: "View history →" }));
  fireEvent.click(await screen.findByText("Critical drift"));
  expect(screen.getByRole("heading", { name: "Batch metrics" })).toBeVisible();
  await waitFor(() => expect(api.batch).toHaveBeenCalledWith(1, 3));
  expect(await screen.findByRole("alert")).toHaveTextContent("Cannot load batch: Batch unavailable");
});

it("preserves unsaved monitoring settings while switching views", async () => {
  const update = vi.spyOn(api, "updateSettings").mockResolvedValue(makeProject());
  renderDashboard();
  const nav = screen.getByRole("navigation", { name: "Project navigation" });
  fireEvent.click(within(nav).getByRole("button", { name: "Project settings" }));
  fireEvent.change(screen.getByLabelText(/PSI threshold/), { target: { value: "0.3" } });
  fireEvent.click(within(nav).getByRole("button", { name: "Overview" }));
  fireEvent.click(within(nav).getByRole("button", { name: "Project settings" }));
  expect(screen.getByRole("spinbutton", { name: /PSI threshold/ })).toHaveValue(0.3);
  fireEvent.click(screen.getByRole("button", { name: "Save (1)" }));
  await waitFor(() => expect(update).toHaveBeenCalledWith(1, { psi_threshold: 0.3 }));
});

it("opens models from an approval banner and keeps collapsed navigation accessible", async () => {
  renderDashboard(makeSummary({ pending_approval: 2 }));
  fireEvent.click(screen.getByRole("button", { name: "Collapse sidebar" }));
  expect(screen.getByRole("button", { name: "History" })).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Review in Models" }));
  expect(screen.getByRole("heading", { name: "Models" })).toBeVisible();
  await waitFor(() => expect(api.models).toHaveBeenCalledWith(1));
});
