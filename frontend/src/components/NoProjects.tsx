export default function NoProjects({ canCreate, onCreate }: { canCreate: boolean; onCreate: () => void }) {
  return (
    <section className="empty-workspace">
      <div className="welcome-copy">
        <p className="eyebrow">YOUR WORKSPACE</p>
        <h2>Know when your model changes.</h2>
        <p>Bring your model into SentinelML to monitor production data, understand drift, and track performance over time.</p>
      </div>
      <div className="onboarding-card">
        <div className="onboarding-icon" aria-hidden="true">◈</div>
        <p className="eyebrow">GET STARTED</p>
        <h3>Create your first project</h3>
        <p>Each project monitors one classification model. Prepare these files before you begin:</p>
        <div className="onboarding-steps">
          <div><span>01</span><strong>Reference data</strong><p>A labelled CSV representing your expected inputs.</p></div>
          <div><span>02</span><strong>Model or predictions</strong><p>Upload an MLflow model zip or a CSV of reference predictions.</p></div>
          <div><span>03</span><strong>Connect your service</strong><p>Use the project ID and one-time API key to send events.</p></div>
        </div>
        <p className="onboarding-note">Want retraining? Add a training script and requirements when creating your project.</p>
      <span title={canCreate ? undefined : "The project limit of this instance is reached"} className="tooltip-wrap">
        <button className="btn btn-start" onClick={onCreate} disabled={!canCreate}>
          + Create project
        </button>
      </span>
      </div>
    </section>
  );
}
