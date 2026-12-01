import { useState, type FormEvent } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "../lib/api";
import type { Project } from "../lib/types";
import { ErrorNote, Modal } from "./ui";

export default function EditProjectDialog({ project, onClose }: { project: Project; onClose: () => void }) {
  const [name, setName] = useState(project.name);
  const [description, setDescription] = useState(project.description);
  const queryClient = useQueryClient();
  const mutation = useMutation({
    mutationFn: () => api.updateProject(project.id, { name: name.trim(), description: description.trim() }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["project", project.id] });
      queryClient.invalidateQueries({ queryKey: ["projects"] });
      onClose();
    },
  });
  const submit = (event: FormEvent) => {
    event.preventDefault();
    mutation.mutate();
  };
  return (
    <Modal title="Edit project" onClose={onClose}>
      <form className="create-form" onSubmit={submit}>
        <p className="muted">Update the display details. The project ID and MLflow model name stay the same.</p>
        <label className="field">
          <span className="field-head">Project name</span>
          <input className="input" value={name} onChange={(event) => setName(event.target.value)} maxLength={80} required autoFocus />
        </label>
        <label className="field">
          <span className="field-head">Description</span>
          <textarea className="input" value={description} onChange={(event) => setDescription(event.target.value)} maxLength={2000} rows={4} />
        </label>
        <ErrorNote error={mutation.error?.message} />
        <div className="modal-actions">
          <button type="button" className="btn btn-ghost" onClick={onClose}>Cancel</button>
          <button className="btn btn-start" type="submit" disabled={!name.trim() || mutation.isPending}>
            {mutation.isPending ? "Saving…" : "Save changes"}
          </button>
        </div>
      </form>
    </Modal>
  );
}
