import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClientProvider } from "@tanstack/react-query";
import { api } from "../lib/api";
import { createQueryClient } from "../lib/queryClient";
import SlackSection from "./SlackSection";

afterEach(() => vi.restoreAllMocks());

it("saves a project webhook, tests it and displays failures for retry", async () => {
  vi.spyOn(api, "slack").mockResolvedValue({
    configured: true, pending: 0, failed: 1, total: 1,
    deliveries: [{ id: 7, title: "Drift detected", status: "failed", attempts: 5, last_error: "Slack returned HTTP 500",
      retryable: true, created_at: "2026-01-01T00:00:00Z", updated_at: "2026-01-01T00:00:00Z" }],
  });
  const save = vi.spyOn(api, "configureSlack").mockResolvedValue();
  const test = vi.spyOn(api, "testSlack").mockRejectedValue(new Error("Slack test failed"));
  const retry = vi.spyOn(api, "retrySlack").mockResolvedValue();
  vi.spyOn(window, "confirm").mockReturnValue(true);
  render(<QueryClientProvider client={createQueryClient()}><SlackSection projectId={1} pollMs={false} /></QueryClientProvider>);
  const input = await screen.findByLabelText(/Slack webhook URL/);
  expect(input).toHaveAttribute("type", "password");
  fireEvent.change(input, { target: { value: "https://hooks.slack.com/services/a/b/c" } });
  fireEvent.click(screen.getByRole("button", { name: "Save webhook" }));
  await waitFor(() => expect(save).toHaveBeenCalledWith(1, "https://hooks.slack.com/services/a/b/c"));
  await waitFor(() => expect(input).toHaveValue(""));
  fireEvent.click(screen.getByRole("button", { name: "Send test" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Slack test failed");
  expect(test).toHaveBeenCalledWith(1);
  fireEvent.click(screen.getByRole("button", { name: "Retry" }));
  await waitFor(() => expect(retry).toHaveBeenCalledWith(1, 7));
  expect(screen.getByText("Drift detected")).toBeInTheDocument();
});

it("disables a configured webhook only after confirmation", async () => {
  vi.spyOn(api, "slack").mockResolvedValue({ configured: true, pending: 1, failed: 0, total: 0, deliveries: [] });
  const disable = vi.spyOn(api, "disableSlack").mockResolvedValue();
  const confirm = vi.spyOn(window, "confirm").mockReturnValueOnce(false).mockReturnValueOnce(true);
  render(<QueryClientProvider client={createQueryClient()}><SlackSection projectId={2} pollMs={false} /></QueryClientProvider>);
  const button = await screen.findByRole("button", { name: "Disable" });
  fireEvent.click(button);
  expect(disable).not.toHaveBeenCalled();
  fireEvent.click(button);
  await waitFor(() => expect(disable).toHaveBeenCalledWith(2));
  expect(confirm).toHaveBeenCalledTimes(2);
});

it("shows a settings loading error", async () => {
  vi.spyOn(api, "slack").mockRejectedValue(new Error("Service unavailable"));
  const queryClient = createQueryClient();
  queryClient.setDefaultOptions({ queries: { retry: false } });
  render(<QueryClientProvider client={queryClient}><SlackSection projectId={3} pollMs={false} /></QueryClientProvider>);
  expect(await screen.findByRole("alert")).toHaveTextContent("Could not load Slack settings: Service unavailable");
});
