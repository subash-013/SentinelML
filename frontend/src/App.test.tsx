import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClientProvider } from "@tanstack/react-query";
import App from "./App";
import { createQueryClient } from "./lib/queryClient";
import { makeProject, makeSummary, system, traffic } from "./test/fixtures";
import { api } from "./lib/api";

vi.mock("./components/BatchMetrics", () => ({
  default: ({ batch }: { batch?: { batch_number: number } }) => <div>{batch ? `Loaded batch ${batch.batch_number}` : "Loading requested batch"}</div>,
}));

const jsonResponse = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

describe("App authentication", () => {
  beforeEach(() => vi.spyOn(api, "traffic").mockResolvedValue(traffic));
  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
    window.history.replaceState({}, "", "/");
  });

  it("shows the login screen when the session is missing", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(jsonResponse({ username: null })));
    render(<QueryClientProvider client={createQueryClient()}><App /></QueryClientProvider>);
    expect(await screen.findByRole("button", { name: "Sign in" })).toBeInTheDocument();
  });

  it("returns to the login screen when any request answers 401", async () => {
    const fetchMock = vi.fn((url: string) =>
      Promise.resolve(url === "/api/auth/me" ? jsonResponse({ username: "admin" }) : jsonResponse({ detail: "Sign in to the dashboard first" }, 401)),
    );
    vi.stubGlobal("fetch", fetchMock);
    render(<QueryClientProvider client={createQueryClient()}><App /></QueryClientProvider>);
    expect(await screen.findByRole("button", { name: "Sign in" })).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith("/api/system", expect.objectContaining({ credentials: "same-origin" }));
  });

  it("authenticates direct alerts-page visits and supports signing out", async () => {
    window.history.replaceState({}, "", "/alerts");
    const fetchMock = vi.fn((url: string) => Promise.resolve(jsonResponse(
      url === "/api/auth/me" ? { username: "admin" } : url === "/api/system" ? system :
        url === "/api/auth/logout" ? { signed_out: true } : { items: [], total: 0, unread: 0 },
    )));
    vi.stubGlobal("fetch", fetchMock);
    render(<QueryClientProvider client={createQueryClient()}><App /></QueryClientProvider>);
    expect(await screen.findByRole("heading", { name: "Critical alerts" })).toBeInTheDocument();
    expect(await screen.findByText("No critical alerts yet.")).toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalledWith("/api/projects", expect.anything());
    fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
    expect(await screen.findByRole("button", { name: "Sign in" })).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledWith("/api/auth/logout", expect.objectContaining({ method: "POST" }));
  });

  it("requires sign-in on the alerts route without loading protected alerts", async () => {
    window.history.replaceState({}, "", "/alerts");
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ username: null }));
    vi.stubGlobal("fetch", fetchMock);
    render(<QueryClientProvider client={createQueryClient()}><App /></QueryClientProvider>);
    expect(await screen.findByRole("button", { name: "Sign in" })).toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalledWith("/api/alerts?limit=50&offset=0", expect.anything());
  });

  it("keeps the branded header visible while checking the session without loading protected data", async () => {
    let resolveAuth!: (response: Response) => void;
    const fetchMock = vi.fn((url: string) => url === "/api/auth/me"
      ? new Promise<Response>((resolve) => { resolveAuth = resolve; })
      : Promise.resolve(jsonResponse(url === "/api/system" ? system : url === "/api/projects" ? [] : { items: [], total: 0, unread: 0 })));
    vi.stubGlobal("fetch", fetchMock);
    render(<QueryClientProvider client={createQueryClient()}><App /></QueryClientProvider>);
    const header = screen.getByRole("banner");
    expect(screen.getByRole("heading", { name: "SentinelML" })).toBeInTheDocument();
    expect(screen.getByRole("main", { name: "Loading workspace" })).toHaveAttribute("aria-busy", "true");
    expect(screen.queryByRole("button", { name: "Sign out" })).not.toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledTimes(1);
    await act(async () => resolveAuth(jsonResponse({ username: "admin" })));
    expect(await screen.findByRole("main", { name: "Projects" })).toBeInTheDocument();
    expect(screen.getByRole("banner")).toBe(header);
  });

  it("returns from alerts to the dashboard without remounting the header or rechecking authentication and supports history navigation", async () => {
    window.history.replaceState({}, "", "/alerts");
    const fetchMock = vi.fn((url: string) => Promise.resolve(jsonResponse(
      url === "/api/auth/me" ? { username: "admin" } : url === "/api/system" ? system :
        url === "/api/projects" ? [] : { items: [], total: 0, unread: 0 },
    )));
    vi.stubGlobal("fetch", fetchMock);
    render(<QueryClientProvider client={createQueryClient()}><App /></QueryClientProvider>);
    expect(await screen.findByRole("heading", { name: "Critical alerts" })).toBeInTheDocument();
    const header = screen.getByRole("banner");
    const pushState = vi.spyOn(window.history, "pushState");
    fireEvent.click(screen.getByRole("link", { name: /Dashboard/ }));
    expect(pushState).toHaveBeenCalledWith(null, "", "/");
    expect(await screen.findByRole("main", { name: "Projects" })).toBeInTheDocument();
    expect(screen.getByRole("banner")).toBe(header);
    act(() => {
      window.history.replaceState({}, "", "/alerts");
      window.dispatchEvent(new PopStateEvent("popstate"));
    });
    expect(await screen.findByRole("heading", { name: "Critical alerts" })).toBeInTheDocument();
    expect(screen.getByRole("banner")).toBe(header);
    expect(fetchMock.mock.calls.filter(([url]) => url === "/api/auth/me")).toHaveLength(1);
  });

  it("uses the current tab for the bell and returns home from both a project and alerts through the brand link", async () => {
    const summary = makeSummary();
    const fetchMock = vi.fn((url: string) => Promise.resolve(jsonResponse(
      url === "/api/auth/me" ? { username: "admin" } : url === "/api/system" ? system :
        url === "/api/projects" ? [summary] : url === "/api/projects/1/summary" ? summary :
          url.startsWith("/api/projects/1/activity") ? [] : { items: [], total: 0, unread: 0 },
    )));
    vi.stubGlobal("fetch", fetchMock);
    render(<QueryClientProvider client={createQueryClient()}><App /></QueryClientProvider>);
    const tile = await screen.findByRole("button", { name: /Income model/ });
    const header = screen.getByRole("banner");
    const home = screen.getByRole("link", { name: "SentinelML home" });
    expect(home).toHaveAttribute("href", "/");
    expect(home).not.toHaveAttribute("target");

    fireEvent.click(tile);
    expect(await screen.findByRole("heading", { name: "Overview" })).toBeInTheDocument();
    expect(window.location.pathname).toBe("/");
    fireEvent.click(home);
    expect(await screen.findByRole("main", { name: "Projects" })).toBeInTheDocument();
    expect(screen.queryByRole("complementary")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("link", { name: /Critical alerts/ }));
    expect(await screen.findByRole("heading", { name: "Critical alerts" })).toBeInTheDocument();
    expect(window.location.pathname).toBe("/alerts");
    expect(screen.getByRole("banner")).toBe(header);
    fireEvent.click(screen.getByRole("link", { name: "SentinelML home" }));
    expect(await screen.findByRole("main", { name: "Projects" })).toBeInTheDocument();
    expect(window.location.pathname).toBe("/");
    expect(screen.getByRole("banner")).toBe(header);
    expect(fetchMock.mock.calls.filter(([url]) => url === "/api/auth/me")).toHaveLength(1);
  });

  it("opens the exact alert batch without reloading and acknowledges it only after the batch loads", async () => {
    window.history.replaceState({}, "", "/alerts");
    const item = { id: 8, project_id: 2, project_name: "Project 2", batch_number: 14, title: "Critical drift",
      severity: "critical", kind: "alert", viewed_at: null, created_at: "2026-01-01T10:00:00Z", details: {} };
    const summary = makeSummary({ project: makeProject({ id: 2, name: "Project 2" }) });
    let resolveBatch!: (response: Response) => void;
    const fetchMock = vi.fn((url: string): Promise<Response> => {
      if (url === "/api/projects/2/batches/14") return new Promise((resolve) => { resolveBatch = resolve; });
      return Promise.resolve(jsonResponse(
        url === "/api/auth/me" ? { username: "admin" } : url === "/api/system" ? system :
          url === "/api/projects" ? [summary] : url === "/api/projects/2/summary" ? summary :
            url === "/api/alerts/2/8/viewed" ? { viewed: true } :
              { items: [item], total: 1, unread: 1 },
      ));
    });
    vi.stubGlobal("fetch", fetchMock);
    render(<QueryClientProvider client={createQueryClient()}><App /></QueryClientProvider>);
    const link = await screen.findByRole("link", { name: /Open Project 2 batch 14/ });
    const header = screen.getByRole("banner");
    fireEvent.click(link);
    expect(await screen.findByRole("heading", { name: "Batch metrics" })).toBeInTheDocument();
    await waitFor(() => expect(fetchMock).toHaveBeenCalledWith("/api/projects/2/batches/14", expect.anything()));
    expect(fetchMock).not.toHaveBeenCalledWith("/api/alerts/2/8/viewed", expect.anything());
    await act(async () => resolveBatch(jsonResponse({ batch_number: 14 })));
    expect(await screen.findByText("Loaded batch 14")).toBeInTheDocument();
    await waitFor(() => expect(fetchMock).toHaveBeenCalledWith("/api/alerts/2/8/viewed", expect.objectContaining({ method: "POST" })));
    expect(screen.getByRole("banner")).toBe(header);
    expect(window.location.search).toBe("?project=2&alert=8&batch=14");
    expect(fetchMock.mock.calls.filter(([url]) => url === "/api/auth/me")).toHaveLength(1);
    expect(fetchMock.mock.calls.filter(([url]) => url === "/api/alerts/2/8/viewed")).toHaveLength(1);
    fireEvent.click(screen.getByRole("link", { name: "SentinelML home" }));
    expect(await screen.findByRole("main", { name: "Projects" })).toBeInTheDocument();
    expect(window.location.search).toBe("");
    expect(screen.getByRole("banner")).toBe(header);
  });

  it.each(["batch", "acknowledgement", "mismatch"])("reports a failed %s without claiming successful acknowledgement", async (failure) => {
    window.history.replaceState({}, "", "/?project=2&alert=8&batch=14");
    const summary = makeSummary({ project: makeProject({ id: 2 }) });
    const fetchMock = vi.fn((url: string) => {
      if (url === "/api/projects/2/batches/14") return Promise.resolve(
        failure === "batch" ? jsonResponse({ detail: "Batch unavailable" }, 404) : jsonResponse({ batch_number: failure === "mismatch" ? 99 : 14 }),
      );
      if (url === "/api/alerts/2/8/viewed") return Promise.resolve(jsonResponse({ detail: "Acknowledgement unavailable" }, 503));
      return Promise.resolve(jsonResponse(
        url === "/api/auth/me" ? { username: "admin" } : url === "/api/system" ? system :
          url === "/api/projects" ? [summary] : url === "/api/projects/2/summary" ? summary : { items: [], total: 0, unread: 0 },
      ));
    });
    vi.stubGlobal("fetch", fetchMock);
    render(<QueryClientProvider client={createQueryClient()}><App /></QueryClientProvider>);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      failure === "batch" ? "Batch unavailable" : failure === "mismatch" ? "received a different batch" : "Acknowledgement unavailable",
    );
    if (failure !== "acknowledgement") {
      expect(fetchMock).not.toHaveBeenCalledWith("/api/alerts/2/8/viewed", expect.anything());
      expect(screen.queryByText("Loaded batch 14")).not.toBeInTheDocument();
      expect(screen.queryByText("Loaded batch 99")).not.toBeInTheDocument();
    } else {
      expect(screen.getByText("Loaded batch 14")).toBeInTheDocument();
      expect(fetchMock.mock.calls.filter(([url]) => url === "/api/alerts/2/8/viewed")).toHaveLength(1);
    }
  });

  it("rejects malformed alert links rather than opening or acknowledging a different batch", async () => {
    window.history.replaceState({}, "", "/?project=2&alert=8&batch=0");
    const fetchMock = vi.fn((url: string) => Promise.resolve(jsonResponse(
      url === "/api/auth/me" ? { username: "admin" } : url === "/api/system" ? system : { items: [], total: 0, unread: 0 },
    )));
    vi.stubGlobal("fetch", fetchMock);
    render(<QueryClientProvider client={createQueryClient()}><App /></QueryClientProvider>);
    expect(await screen.findByRole("alert")).toHaveTextContent("This alert link is invalid");
    expect(fetchMock.mock.calls.some(([url]) => url.startsWith("/api/projects/"))).toBe(false);
    expect(fetchMock.mock.calls.some(([url]) => url.endsWith("/viewed"))).toBe(false);
  });
});
