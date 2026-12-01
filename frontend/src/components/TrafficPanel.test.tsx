import { act, fireEvent, render, screen } from "@testing-library/react";
import { QueryClientProvider } from "@tanstack/react-query";
import { api } from "../lib/api";
import type { TrafficView } from "../lib/types";
import { createQueryClient } from "../lib/queryClient";
import { traffic } from "../test/fixtures";
import Chart from "./Chart";
import TrafficPanel from "./TrafficPanel";

vi.mock("./Chart", () => ({ default: vi.fn(() => <div>Traffic plot</div>), PALETTE: { blue: "#38bdf8" } }));

afterEach(() => { vi.restoreAllMocks(); vi.useRealTimers(); });

function renderTraffic(pollMs: number | false = 5000) {
  const client = createQueryClient();
  client.setDefaultOptions({ queries: { retry: false } });
  return render(<QueryClientProvider client={client}><TrafficPanel projectId={2} pollMs={pollMs} /></QueryClientProvider>);
}

it("loads real arrivals into a zero-filled area chart without claiming idle while loading", async () => {
  let resolve!: (value: TrafficView) => void;
  const request = vi.spyOn(api, "traffic").mockImplementation(() => new Promise((done) => { resolve = done; }));
  renderTraffic();
  expect(screen.getByRole("status")).toHaveTextContent("Loading");
  expect(screen.queryByText("Idle")).not.toBeInTheDocument();
  const points = traffic.points.map((point, index) => ({ ...point, events: index === 59 ? 12 : 0 }));
  await act(async () => resolve({ ...traffic, points, receiving: true, last_received_at: "2026-01-01T10:59:50Z" }));
  expect(await screen.findByText("Receiving", { exact: true })).toBeInTheDocument();
  expect(request).toHaveBeenCalledWith(2);
  expect(screen.getByText("12", { exact: true })).toBeInTheDocument();
  expect(vi.mocked(Chart).mock.lastCall?.[0].data).toMatchObject([{
    type: "scatter", fill: "tozeroy", y: [...Array(59).fill(0), 12],
  }]);
});

it.each([
  { receiving: false, last_received_at: null, pollMs: 5000, label: "No traffic yet" },
  { receiving: false, last_received_at: "2026-01-01T10:30:00Z", pollMs: 5000, label: "Idle" },
  { receiving: true, last_received_at: "2026-01-01T10:59:50Z", pollMs: false, label: "Refresh paused" },
] as const)("shows $label without inventing traffic", async ({ receiving, last_received_at, pollMs, label }) => {
  vi.spyOn(api, "traffic").mockResolvedValue({ ...traffic, receiving, last_received_at });
  renderTraffic(pollMs);
  expect(await screen.findByText(label, { exact: true })).toBeInTheDocument();
});

it("reports failures as unavailable rather than idle and supports retrying", async () => {
  vi.spyOn(api, "traffic").mockRejectedValueOnce(new Error("Service unavailable")).mockResolvedValue(traffic);
  renderTraffic();
  expect(await screen.findByRole("alert")).toHaveTextContent("Cannot load traffic: Service unavailable");
  expect(screen.getByRole("status")).toHaveTextContent("Unavailable");
  expect(screen.queryByText("Idle")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Retry traffic" }));
  expect(await screen.findByText("No traffic yet", { exact: true })).toBeInTheDocument();
});

it("polls with auto refresh and stops when it is disabled", async () => {
  vi.useFakeTimers();
  const request = vi.spyOn(api, "traffic").mockResolvedValue(traffic);
  const client = createQueryClient();
  const view = render(<QueryClientProvider client={client}><TrafficPanel projectId={2} pollMs={5000} /></QueryClientProvider>);
  await act(async () => { await vi.advanceTimersByTimeAsync(0); });
  expect(request).toHaveBeenCalledTimes(1);
  await act(async () => { await vi.advanceTimersByTimeAsync(5000); });
  expect(request).toHaveBeenCalledTimes(2);
  view.rerender(<QueryClientProvider client={client}><TrafficPanel projectId={2} pollMs={false} /></QueryClientProvider>);
  await act(async () => { await vi.advanceTimersByTimeAsync(15000); });
  expect(request).toHaveBeenCalledTimes(2);
  view.unmount();
});
