import { fireEvent, render, screen } from "@testing-library/react";
import ProjectSelector from "./ProjectSelector";
import ProjectMetrics from "./ProjectMetrics";
import { OverallStatusBadge } from "./ui";
import { makeProject, makeSummary } from "../test/fixtures";

describe("ProjectSelector", () => {
  const projects = [
    makeSummary({ project: makeProject({ id: 1, name: "Income model" }), overall_status: "Critical" }),
    makeSummary({ project: makeProject({ id: 2, name: "Fraud model", status: "draft" }), overall_status: "Setting up" }),
  ];

  it("lists projects with their overall status and selects one", () => {
    const onSelect = vi.fn();
    render(<ProjectSelector projects={projects} selectedProjectId={1} onSelect={onSelect} />);
    fireEvent.click(screen.getByRole("button", { name: "Select project" }));
    expect(screen.getByText("Critical")).toHaveStyle({ color: "#ef4444" });
    expect(screen.getByText("Setting up")).toBeInTheDocument();
    fireEvent.click(screen.getByText("Fraud model"));
    expect(onSelect).toHaveBeenCalledWith(2);
  });
});

describe("overall status", () => {
  it("colours the badge by overall status", () => {
    render(<OverallStatusBadge status="Paused" />);
    expect(screen.getByRole("status")).toHaveTextContent("Paused");
    expect(screen.getByRole("status")).toHaveStyle({ color: "#94a3b8" });
  });

  it("never shows Healthy signals for a paused project", () => {
    render(<ProjectMetrics summary={makeSummary({ overall_status: "Paused", project: makeProject({ status: "paused" }) })} />);
    expect(screen.queryByText("Healthy")).not.toBeInTheDocument();
    expect(screen.getAllByText("Paused").length).toBeGreaterThanOrEqual(3);
  });
});
