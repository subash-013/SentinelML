import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClientProvider } from "@tanstack/react-query";
import { api } from "../lib/api";
import { createQueryClient } from "../lib/queryClient";
import { makeProject } from "../test/fixtures";
import EditProjectDialog from "./EditProjectDialog";

afterEach(() => vi.restoreAllMocks());

it("saves edited details and closes the dialog", async () => {
  const update = vi.spyOn(api, "updateProject").mockResolvedValue(makeProject({ name: "New name" }));
  const close = vi.fn();
  render(<QueryClientProvider client={createQueryClient()}><EditProjectDialog project={makeProject()} onClose={close} /></QueryClientProvider>);
  fireEvent.change(screen.getByLabelText("Project name"), { target: { value: " New name " } });
  fireEvent.change(screen.getByLabelText("Description"), { target: { value: " A description " } });
  fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
  await waitFor(() => expect(update).toHaveBeenCalledWith(1, { name: "New name", description: "A description" }));
  await waitFor(() => expect(close).toHaveBeenCalled());
});

it("keeps the dialog open when saving fails", async () => {
  vi.spyOn(api, "updateProject").mockRejectedValue(new Error("Project name already exists"));
  const close = vi.fn();
  render(<QueryClientProvider client={createQueryClient()}><EditProjectDialog project={makeProject()} onClose={close} /></QueryClientProvider>);
  fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Project name already exists");
  expect(close).not.toHaveBeenCalled();
});
