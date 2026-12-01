import { fireEvent, render, screen } from "@testing-library/react";
import { QueryClientProvider } from "@tanstack/react-query";
import { api } from "../lib/api";
import { createQueryClient } from "../lib/queryClient";
import AlertBell from "./AlertBell";

afterEach(() => vi.restoreAllMocks());

it("opens the dedicated alerts route in the current tab without marking alerts viewed", async () => {
  vi.spyOn(api, "criticalAlerts").mockResolvedValue({ items: [], total: 2, unread: 2 });
  const viewOne = vi.spyOn(api, "viewAlert");
  const viewAll = vi.spyOn(api, "viewAllAlerts");
  const onOpen = vi.fn();
  render(<QueryClientProvider client={createQueryClient()}><AlertBell onOpen={onOpen} /></QueryClientProvider>);
  const link = await screen.findByRole("link", { name: "Critical alerts, 2 unviewed" });
  expect(link).toHaveAttribute("href", "/alerts");
  expect(link).not.toHaveAttribute("target");
  fireEvent.click(link);
  expect(onOpen).toHaveBeenCalledOnce();
  expect(viewOne).not.toHaveBeenCalled();
  expect(viewAll).not.toHaveBeenCalled();
  expect(screen.queryByRole("region", { name: "Critical alerts" })).not.toBeInTheDocument();
});

it("reports count-loading errors without displaying a false zero count", async () => {
  vi.spyOn(api, "criticalAlerts").mockRejectedValue(new Error("Service unavailable"));
  const client = createQueryClient();
  client.setDefaultOptions({ queries: { retry: false } });
  render(<QueryClientProvider client={client}><AlertBell onOpen={vi.fn()} /></QueryClientProvider>);
  const link = await screen.findByRole("link", { name: "Critical alerts, updates unavailable" });
  expect(link).toHaveAttribute("title", expect.stringContaining("Service unavailable"));
  expect(screen.queryByText("0")).not.toBeInTheDocument();
});
