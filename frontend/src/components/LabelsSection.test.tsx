import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import LabelsSection from "./LabelsSection";
import type { LabelReport, LabelsView } from "../lib/types";

const labels: LabelsView = { events: 1000, labelled: 250, coverage: 0.25, label_values: ["<=50K", ">50K"], uploads: [] };

const report: LabelReport = {
  upload_id: 7,
  total_rows: 5,
  matched: 2,
  replaced: 0,
  unknown_event: 1,
  duplicate: 0,
  conflicting: 1,
  invalid_label: 1,
  problems: [
    { event_id: "evt-9", label: ">50K", problem: "no stored event with this event_id" },
    { event_id: "evt-3", label: "maybe", problem: "label must be one of ['<=50K', '>50K']" },
  ],
};

describe("LabelsSection", () => {
  it("explains the format, uploads with the replace flag and renders the report", async () => {
    const onUpload = vi.fn().mockResolvedValue(report);
    render(<LabelsSection labels={labels} acceptsLabels onUpload={onUpload} />);
    expect(screen.getByText("25.0%")).toBeInTheDocument();
    expect(screen.getAllByText(">50K").length).toBeGreaterThan(0);

    const file = new File(["event_id,correct_label\n"], "labels.csv", { type: "text/csv" });
    fireEvent.change(screen.getByLabelText("Label CSV file"), { target: { files: [file] } });
    fireEvent.click(screen.getByLabelText(/Replace existing labels/));
    fireEvent.click(screen.getByRole("button", { name: "Upload labels" }));

    await waitFor(() => expect(screen.getByText("Upload result (upload #7)")).toBeInTheDocument());
    expect(onUpload).toHaveBeenCalledWith(file, true);
    expect(screen.getByText("no stored event with this event_id")).toBeInTheDocument();
    expect(screen.getByText(/use “Replace existing labels”|Replace existing labels” to correct/)).toBeInTheDocument();
  });

  it("shows the backend error when the upload is refused", async () => {
    render(<LabelsSection labels={labels} acceptsLabels onUpload={vi.fn().mockRejectedValue(new Error("The label file needs the columns event_id and correct_label"))} />);
    fireEvent.change(screen.getByLabelText("Label CSV file"), { target: { files: [new File(["x"], "bad.csv")] } });
    fireEvent.click(screen.getByRole("button", { name: "Upload labels" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("needs the columns event_id and correct_label");
  });

  it("does not offer uploads for projects that do not accept labels", () => {
    render(<LabelsSection labels={labels} acceptsLabels={false} onUpload={vi.fn()} />);
    expect(screen.queryByRole("button", { name: "Upload labels" })).not.toBeInTheDocument();
  });
});
