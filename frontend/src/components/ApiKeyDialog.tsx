import type { RevealedKey } from "./Workspace";
import { CopyButton, Modal } from "./ui";

export default function ApiKeyDialog({ revealed, onClose }: { revealed: RevealedKey; onClose: () => void }) {
  return (
    <Modal title={`API key for ${revealed.projectName}`} onClose={onClose}>
      <p className="warning-text">Store this key now. It is not shown again; if you lose it, regenerate a new one.</p>
      <p>Project ID: <strong>{revealed.projectId}</strong></p>
      <div className="secret-row">
        <code className="secret">{revealed.apiKey}</code>
        <CopyButton text={revealed.apiKey} />
      </div>
      <p className="note">Your model service sends it in the X-API-Key header when posting prediction events and deployment reports.</p>
      <div className="modal-actions">
        <button className="btn btn-start" onClick={onClose}>
          I have stored the key
        </button>
      </div>
    </Modal>
  );
}
