import { useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorMessage } from "../lib/api";
import { fmtTime } from "../lib/format";
import { Card, Empty, ErrorNote } from "./ui";

export default function SlackSection({ projectId, pollMs, active = true }: { projectId: number; pollMs: number | false; active?: boolean }) {
  const queryClient = useQueryClient();
  const key = ["project", projectId, "slack"];
  const [offset, setOffset] = useState(0);
  const [webhook, setWebhook] = useState("");
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const status = useQuery({ queryKey: [...key, offset], queryFn: () => api.slack(projectId, offset), enabled: active, refetchInterval: active ? pollMs : false });
  const action = useMutation({
    mutationFn: async (operation: { type: "save" | "remove" | "test" | "retry"; id?: number }) => {
      if (operation.type === "save") return api.configureSlack(projectId, webhook);
      if (operation.type === "remove") return api.disableSlack(projectId);
      if (operation.type === "test") return api.testSlack(projectId);
      if (operation.id === undefined) throw new Error("Missing delivery ID");
      return api.retrySlack(projectId, operation.id);
    },
    onSuccess: (_result, operation) => {
      setError(null);
      if (operation.type === "save") setWebhook("");
      setMessage({ save: "Slack configuration saved.", remove: "Slack notifications disabled.",
        test: "Test message accepted by Slack.", retry: "Delivery queued for retry." }[operation.type]);
      queryClient.invalidateQueries({ queryKey: key });
    },
    onError: (failure) => {
      setMessage(null);
      setError(errorMessage(failure));
    },
  });
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (status.data?.configured && !window.confirm("Replace the webhook? Pending deliveries will fail and cannot be sent to a different webhook.")) return;
    action.mutate({ type: "save" });
  };
  if (status.isLoading) return <Empty>Loading Slack settings…</Empty>;
  if (status.isError || !status.data) return <ErrorNote error={`Could not load Slack settings: ${errorMessage(status.error)}`} />;
  const { configured, pending, failed, total, deliveries } = status.data;

  return (
    <div className="stack">
      <Card title="Project Slack channel">
        <p className="small">
          {configured ? "Configured" : "Not configured"} · Each project uses its own Slack incoming webhook.
          Create a webhook for the desired channel in <a href="https://docs.slack.dev/messaging/sending-messages-using-incoming-webhooks/" target="_blank" rel="noreferrer">Slack</a>.
        </p>
        <form className="upload-form" onSubmit={submit}>
          <label htmlFor="slack-webhook">Slack webhook URL {configured && "(enter a new URL to replace)"}</label>
          <input id="slack-webhook" className="input" type="password" autoComplete="off" value={webhook}
            onChange={(event) => setWebhook(event.target.value)} />
          <div className="button-row">
            <button type="submit" className="btn btn-start btn-sm" disabled={!webhook.trim() || action.isPending}>Save webhook</button>
            <button type="button" className="btn btn-sm" disabled={!configured || action.isPending}
              onClick={() => action.mutate({ type: "test" })}>Send test</button>
            <button type="button" className="btn btn-sm" disabled={!configured || action.isPending}
              onClick={() => {
                if (window.confirm("Disable Slack for this project? Pending deliveries will fail and cannot be sent to a different webhook.")) {
                  action.mutate({ type: "remove" });
                }
              }}>Disable</button>
          </div>
        </form>
        <p className="note">
          Only eligible critical alerts are sent. Delivery is attempted up to five times; failed deliveries can be retried.
          A timeout may cause duplicate messages. Replacing or removing the webhook fails pending deliveries; old alerts are never redirected.
        </p>
        {message && <p role="status">{message}</p>}
        <ErrorNote error={error} />
      </Card>
      <Card title={`Recent deliveries · ${pending} pending · ${failed} failed`}>
        {deliveries.length === 0 ? <Empty>No Slack deliveries yet</Empty> : (
          <div className="table-scroll">
            <table className="table">
              <thead><tr><th>Alert</th><th>Created</th><th>Status</th><th>Attempts</th><th>Last error</th><th>Action</th></tr></thead>
              <tbody>{deliveries.map((delivery) => (
                <tr key={delivery.id}>
                  <td>{delivery.title}</td><td>{fmtTime(delivery.created_at)}</td><td>{delivery.status}</td>
                  <td>{delivery.attempts}</td><td>{delivery.last_error ?? "—"}</td>
                  <td>{delivery.retryable && <button className="btn btn-sm" disabled={action.isPending}
                    onClick={() => action.mutate({ type: "retry", id: delivery.id })}>Retry</button>}</td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        )}
        {total > 20 && <div className="button-row">
          <button type="button" className="btn btn-sm" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - 20))}>Previous</button>
          <span>Showing {offset + 1}–{Math.min(offset + 20, total)} of {total}</span>
          <button type="button" className="btn btn-sm" disabled={offset + 20 >= total} onClick={() => setOffset(offset + 20)}>Next</button>
        </div>}
      </Card>
    </div>
  );
}
