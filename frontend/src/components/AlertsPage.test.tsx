import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClientProvider } from "@tanstack/react-query";
import { api } from "../lib/api";
import { createQueryClient } from "../lib/queryClient";
import type { CriticalAlert } from "../lib/types";
import AlertsPage from "./AlertsPage";
import Header from "./Header";

const alert = (projectId: number, title: string): CriticalAlert => ({
  id: 1, project_id: projectId, project_name: `Project ${projectId}`, title,
  created_at: "2026-01-01T10:00:00+00:00", kind: "alert", severity: "critical",
  batch_number: 4, details: { feature: "age" }, viewed_at: null,
});

afterEach(() => vi.restoreAllMocks());

function renderAlerts(onOpenAlert = vi.fn()) {
  const client = createQueryClient();
  client.setDefaultOptions({ queries: { retry: false } });
  return render(<QueryClientProvider client={client}>
    <Header username="admin" onSignOut={vi.fn()} onHome={vi.fn()} onOpenAlerts={vi.fn()} />
    <AlertsPage onDashboard={vi.fn()} onOpenAlert={onOpenAlert} />
  </QueryClientProvider>);
}

it("opens the alert's project and exact batch without a manual viewed button and supports bulk acknowledgement", async () => {
  let items = [alert(1, "Drift detected"), alert(2, "Training failed")];
  vi.spyOn(api, "criticalAlerts").mockImplementation(async (offset) => ({
    items: items.slice(offset, offset + 50), total: items.length, unread: items.filter((item) => !item.viewed_at).length,
  }));
  const viewOne = vi.spyOn(api, "viewAlert");
  const viewAll = vi.spyOn(api, "viewAllAlerts").mockImplementation(async () => {
    items = items.map((item) => ({ ...item, viewed_at: "2026-01-01" }));
    return { viewed: true };
  });
  const onOpenAlert = vi.fn();
  renderAlerts(onOpenAlert);
  const first = await screen.findByRole("article", { name: "Drift detected" });
  expect(within(first).getByText("Project 1")).toBeInTheDocument();
  expect(within(first).getByText("age")).toBeInTheDocument();
  expect(within(first).getByText("Batch 4")).toBeInTheDocument();
  expect(viewOne).not.toHaveBeenCalled();
  expect(viewAll).not.toHaveBeenCalled();
  expect(screen.queryByRole("button", { name: "Mark viewed" })).not.toBeInTheDocument();
  expect(screen.getByRole("link", { name: /Open Project 1 batch 4/ })).toHaveAttribute("href", "/?project=1&alert=1&batch=4");
  fireEvent.click(first);
  expect(onOpenAlert).toHaveBeenCalledWith(items[0]);
  expect(viewOne).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Mark all viewed" }));
  await waitFor(() => expect(viewAll).toHaveBeenCalledOnce());
  expect(await screen.findByRole("link", { name: /Critical alerts, 0 unviewed/ })).toBeInTheDocument();
  expect(screen.getByText("Drift detected")).toBeInTheDocument();
  expect(screen.getByText("Training failed")).toBeInTheDocument();
});

it("shows loading errors with retry rather than an empty success state", async () => {
  vi.spyOn(api, "criticalAlerts").mockRejectedValueOnce(new Error("Service unavailable"))
    .mockResolvedValue({ items: [], total: 0, unread: 0 });
  renderAlerts();
  expect(await screen.findByRole("alert")).toHaveTextContent("Service unavailable");
  expect(screen.queryByText("No critical alerts yet.")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(await screen.findByText("No critical alerts yet.")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Mark all viewed" })).toBeDisabled();
});

it("loads older alerts with working batch links", async () => {
  const items = Array.from({ length: 51 }, (_, index) => ({ ...alert(1, `Critical ${index + 1}`), id: index + 1 }));
  const fetchAlerts = vi.spyOn(api, "criticalAlerts").mockImplementation(async (offset) => ({
    items: items.slice(offset, offset + 50), total: items.length, unread: items.length,
  }));
  const onOpenAlert = vi.fn();
  renderAlerts(onOpenAlert);
  fireEvent.click(await screen.findByRole("button", { name: "Load older alerts" }));
  const older = await screen.findByRole("article", { name: "Critical 51" });
  expect(fetchAlerts).toHaveBeenCalledWith(50);
  fireEvent.click(older);
  expect(onOpenAlert).toHaveBeenCalledWith(items[50]);
  expect(screen.getByRole("link", { name: /Critical alerts, 51 unviewed/ })).toBeInTheDocument();
  expect(screen.getByText("Showing 51 of 51 alerts")).toBeInTheDocument();
});

it("links alerts without a batch to project history instead of guessing the latest batch", async () => {
  const item = { ...alert(2, "Training failed"), batch_number: null };
  vi.spyOn(api, "criticalAlerts").mockResolvedValue({ items: [item], total: 1, unread: 1 });
  const onOpenAlert = vi.fn();
  renderAlerts(onOpenAlert);
  const link = await screen.findByRole("link", { name: /Open Project 2 history/ });
  expect(link).toHaveAttribute("href", "/?project=2&alert=1");
  expect(screen.getByText("No batch linked")).toBeInTheDocument();
  fireEvent.click(link);
  expect(onOpenAlert).toHaveBeenCalledWith(item);
});
