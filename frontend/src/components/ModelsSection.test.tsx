import { fireEvent, render, screen, within } from "@testing-library/react";
import ModelsSection from "./ModelsSection";
import type { ModelsView } from "../lib/types";
import { makeProject, makeVersion } from "../test/fixtures";

const models: ModelsView = {
  mlflow: { model_name: "sentinelml-income-model", model_url: "http://mlflow/#/models/sentinelml-income-model" },
  production_alias: 2,
  deployed_version: 2,
  versions: [
    makeVersion({
      version: 3,
      source: "retrained",
      stage: "candidate",
      approval_status: "pending",
      deployment_status: "not_deployed",
      deployed_at: null,
      mlflow_url: null,
      comparison: {
        primary_metric: "accuracy",
        candidate: { accuracy: 0.88 },
        current: { accuracy: 0.84 },
        current_version: 2,
        improvement: 0.04,
        min_improvement: 0.005,
        eligible: true,
        holdout_rows: 300,
        training_rows: 700,
      },
    }),
    makeVersion({ version: 2, is_deployed: true, is_baseline: true }),
    makeVersion({ version: 1, stage: "archived", deployment_status: "replaced", user_provided_metrics: { accuracy: 0.9 } }),
  ],
  retraining_requests: [],
  retraining_enabled: true,
  sandbox: { available: true, detail: "" },
};

const versionCard = (version: number) => screen.getByText(`v${version}`, { selector: ".version-name" }).closest(".version-card") as HTMLElement;

describe("ModelsSection", () => {
  it("offers Approve/Decline only for pending versions and Roll back only for earlier deployed versions", () => {
    render(<ModelsSection models={models} project={makeProject()} busy={false} onDecision={() => {}} />);
    expect(within(versionCard(3)).getByRole("button", { name: "Approve" })).toBeInTheDocument();
    expect(within(versionCard(3)).getByRole("button", { name: "Decline" })).toBeInTheDocument();
    expect(within(versionCard(3)).queryByRole("button", { name: /Roll back/ })).not.toBeInTheDocument();

    expect(within(versionCard(2)).queryByRole("button", { name: /Approve|Roll back/ })).not.toBeInTheDocument();
    expect(within(versionCard(1)).getByRole("button", { name: "Roll back to v1" })).toBeInTheDocument();
    expect(within(versionCard(1)).queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
  });

  it("shows the holdout comparison, user-provided metrics and MLflow links only when present", () => {
    render(<ModelsSection models={models} project={makeProject()} busy={false} onDecision={() => {}} />);
    expect(within(versionCard(3)).getByText(/300 holdout rows/)).toBeInTheDocument();
    expect(within(versionCard(3)).getByText("eligible")).toBeInTheDocument();
    expect(within(versionCard(3)).queryByText(/Open in MLflow/)).not.toBeInTheDocument();
    expect(within(versionCard(1)).getByText(/User-provided metrics/)).toBeInTheDocument();
    expect(within(versionCard(2)).getByRole("link", { name: /Open in MLflow/ })).toHaveAttribute("target", "_blank");
  });

  it("reports the chosen decision", () => {
    const onDecision = vi.fn();
    render(<ModelsSection models={models} project={makeProject()} busy={false} onDecision={onDecision} />);
    fireEvent.click(screen.getByRole("button", { name: "Roll back to v1" }));
    expect(onDecision).toHaveBeenCalledWith(1, "rollback");
  });
});
