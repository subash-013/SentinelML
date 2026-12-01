import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClientProvider } from "@tanstack/react-query";
import { SettingsEditor } from "./Sidebar";
import { api } from "../lib/api";
import { createQueryClient } from "../lib/queryClient";
import { makeProject, system } from "../test/fixtures";

const renderEditor = (project = makeProject()) =>
  render(
    <QueryClientProvider client={createQueryClient()}>
      <SettingsEditor project={project} system={system} />
    </QueryClientProvider>,
  );

describe("SettingsEditor", () => {
  afterEach(() => vi.restoreAllMocks());

  it("sends only the changed settings", async () => {
    const updateSettings = vi.spyOn(api, "updateSettings").mockResolvedValue(makeProject());
    renderEditor();
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    fireEvent.change(screen.getByLabelText(/PSI threshold/), { target: { value: "0.3" } });
    fireEvent.click(screen.getByRole("button", { name: "Save (1)" }));
    await waitFor(() => expect(updateSettings).toHaveBeenCalledWith(1, { psi_threshold: 0.3 }));
  });

  it("disables retraining without a training script", () => {
    renderEditor(makeProject({ has_training_script: false }));
    expect(screen.getByLabelText("Automatic retraining")).toBeDisabled();
    expect(screen.getByText(/Needs a training script/)).toBeInTheDocument();
  });
});
