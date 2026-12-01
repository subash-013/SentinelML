import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "./lib/api";
import { AUTH_QUERY_KEY } from "./lib/queryClient";
import { alertHref, type AlertDestination } from "./lib/alerts";
import LoginScreen from "./components/LoginScreen";
import Workspace from "./components/Workspace";
import AlertsPage from "./components/AlertsPage";
import Header from "./components/Header";
import { ErrorNote } from "./components/ui";

const currentLocation = () => window.location.pathname + window.location.search;

function alertDestination(search: string): { destination?: AlertDestination; error?: string } {
  const params = new URLSearchParams(search);
  if (!["project", "batch", "alert"].some((key) => params.has(key))) return {};
  const positiveId = (value: string | null) => value !== null && /^[1-9]\d*$/.test(value) && Number.isSafeInteger(Number(value)) ? Number(value) : null;
  const projectId = positiveId(params.get("project"));
  const alertId = positiveId(params.get("alert"));
  const batchNumber = positiveId(params.get("batch"));
  if (projectId === null || alertId === null || (params.has("batch") && batchNumber === null)) {
    return { error: "This alert link is invalid. Return to Alerts and select the alert again." };
  }
  return { destination: { projectId, batchNumber, alertId } };
}

export default function App() {
  const [location, setLocation] = useState(currentLocation);
  const [workspaceKey, setWorkspaceKey] = useState(0);
  const [path, search = ""] = location.split("?");
  const { destination, error: destinationError } = alertDestination(search);
  const queryClient = useQueryClient();
  const authQuery = useQuery({ queryKey: AUTH_QUERY_KEY, queryFn: api.me, staleTime: Infinity });
  const username = authQuery.data?.username;
  const systemQuery = useQuery({
    queryKey: ["system"], queryFn: api.system, enabled: !!username,
    refetchInterval: 10_000, refetchIntervalInBackground: true,
  });
  const signOut = useMutation({
    mutationFn: api.logout,
    onSettled: () => {
      queryClient.setQueryData(AUTH_QUERY_KEY, { username: null });
      queryClient.removeQueries({ predicate: (query) => query.queryKey[0] !== AUTH_QUERY_KEY[0] });
    },
  });

  useEffect(() => {
    const onPopState = () => setLocation(currentLocation());
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);

  const navigate = (next: string) => {
    if (currentLocation() === next) return;
    window.history.pushState(null, "", next);
    setLocation(next);
  };
  const goHome = () => {
    setWorkspaceKey((current) => current + 1);
    navigate("/");
  };

  if (!authQuery.isPending && !authQuery.isError && !username) return <LoginScreen />;

  return (
    <div className="app">
      {username ? <Header username={username} system={systemQuery.data} onSignOut={() => signOut.mutate()} onHome={goHome} onOpenAlerts={() => navigate("/alerts")} /> : <Header loading onHome={goHome} />}
      {authQuery.isPending ? (
        <main className="main" aria-label="Loading workspace" aria-busy="true">
          <section className="workspace-loading" role="status">
            <p className="eyebrow">YOUR WORKSPACE</p>
            <h2>Loading SentinelML…</h2>
            <p>Connecting to your workspace securely.</p>
            <div className="loading-cards" aria-hidden="true"><div /><div /><div /></div>
          </section>
        </main>
      ) : authQuery.isError ? (
        <main className="main">
          <div className="workspace-loading" role="alert">
            <h2>Cannot reach the SentinelML backend.</h2>
            <p>{authQuery.error.message}</p>
            <button className="btn btn-start" onClick={() => authQuery.refetch()}>Retry</button>
          </div>
        </main>
      ) : path === "/alerts" ? (
        <AlertsPage onDashboard={goHome} onOpenAlert={(alert) => navigate(alertHref(alert))} />
      ) : destinationError ? (
        <main className="main"><ErrorNote error={destinationError} /><button className="btn btn-ghost" onClick={() => navigate("/alerts")}>Return to alerts</button></main>
      ) : <Workspace key={workspaceKey} system={systemQuery.data} destination={destination} onClearDestination={() => { if (destination) navigate("/"); }} />}
    </div>
  );
}
