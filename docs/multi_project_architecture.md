# SentinelML Multi-Project Architecture

> **Status: implemented.** This document is the design behind the code; section 12 lists where the
> implementation refines it. Setup and usage are in the [README](../README.md).

---

## 1. Goal

Each **project** monitors one production model. For each project SentinelML:

1. Detects **data drift**: incoming features compared with reference features.
2. Detects **prediction drift**: incoming predictions compared with reference predictions.
3. Measures **model performance** (accuracy, precision, recall, F1) once correct labels are uploaded.
4. Raises **alerts** when one of these signals degrades.
5. Optionally **retrains** the model with the user's own training script, then waits for **manual approval** before promotion.
6. Records every model version in **MLflow** and gives the user a **direct link** to it. Browsing, comparing and downloading models happen in the MLflow UI.

Every project uses the **same dashboard** SentinelML has today, scoped to that project.

---

## 2. Key terms

| Term | Meaning | Who produces it |
|---|---|---|
| **Reference features** | Representative input data from a period when the model worked well (often its training or validation data). | User, at project creation |
| **Reference predictions** | The model's predictions on representative baseline data. | SentinelML, from the uploaded model (see D6) |
| **Incoming features** | Inputs the production model receives now. | User's model service |
| **Incoming predictions** | What the production model predicted for those inputs. | User's model service |
| **Correct labels** | What actually happened. Often available later. | User, via label upload |
| **Event** | One prediction record: event ID, timestamp, model version, features, prediction. | User's model service |
| **Batch** | A fixed number of events from one project and one model version, analysed together. | SentinelML |

Reference and incoming predictions are both model outputs. They differ only in **when** and **on what data** they were made. Labels are the true answers and are the only way to measure correctness.

---

## 3. What each capability needs

| Capability | Required inputs | Optional |
|---|---|---|
| Data drift | Reference features, incoming features | |
| Prediction drift | Current model (SentinelML generates reference predictions), incoming predictions | Uploaded reference predictions, only for monitoring-only projects without a model (see D6) |
| Performance | Incoming predictions **and** matching correct labels; labelled reference data for the baseline | |
| Feature importance | Model artifact and labelled evaluation data | |
| Retraining | Current model, training script, enough labelled recent data | Training parameters |
| Baseline model stats | Measured by SentinelML on labelled reference data | User-reported metrics (labelled as "user-provided") |

Without labels, SentinelML can still monitor drift, but it **cannot** say whether the model is right or wrong.

---

## 4. Architecture

```text
┌─────────────────────────── USER'S SYSTEMS ───────────────────────────┐
│                                                                      │
│  Application ──► Model service ──► prediction back to application    │
│                       │   ▲                                          │
│      (async copy of   │   │ loads approved version from MLflow       │
│   features+prediction)│   │ and reports the deployed version         │
└───────────────────────┼───┼──────────────────────────────────────────┘
                        ▼   │
┌────────────────────────── SENTINELML INSTANCE ───────────────────────┐
│                                                                      │
│  API  (auth per project)                                             │
│   ├── Projects API ─────► catalog.db (SQLite)                        │
│   ├── Ingestion API ──┐                                              │
│   ├── Labels API ─────┼─► project_<id>.db (one SQLite file/project)  │
│   └── Approvals API ──┘                                              │
│                                                                      │
│  Scheduler                                                           │
│   └── when a project has a full batch (or the max wait passed)       │
│       → put a monitoring job on the job queue                        │
│                                                                      │
│  Monitoring worker pool (size 5, shared by all projects)             │
│   └── drift tests, distribution shift, KDE/category distributions,   │
│       prediction drift, performance → results in project DB          │
│                                                                      │
│  Alerting ──► dashboard, Slack                                       │
│                                                                      │
│  Sandbox runner (separate from the monitoring pool)                  │
│   └── one Docker container per job, no network:                      │
│       user's train(), model predictions, feature importance          │
│                                                                      │
│  Dashboard  (same 5 sections as today, plus 3 new ones, per project) │
│   └── "Open in MLflow" links for every model version                 │
└──────────────────────────────┬───────────────────────────────────────┘
                               ▼
                    MLflow server + UI (SQLite backend, local artifacts):
                    runs, metrics, registry, versions, "production" alias,
                    model files (viewed and downloaded in the MLflow UI)
```

### Responsibilities

| Component | Owns |
|---|---|
| **SentinelML (SQLite)** | `catalog.db`: projects, schemas, settings, job queue, approvals, deployment status. `project_<id>.db`: events, labels, batch results, alerts |
| **MLflow** | Training runs, parameters, metrics, model artifacts, model versions, the `production` alias, and the UI users open to browse and download models |
| **Sandbox runner** | Executing any user-supplied code or model file: training, predictions, feature importance |
| **User's model service** | Serving predictions, sending events, loading the approved version, reporting what it deployed |

SentinelML does **not** keep a separate model registry or a download feature. It stores the MLflow model name and version, and builds a link to that version's page in the MLflow UI.

### Why SQLite works here, and how

SQLite allows only one writer at a time per database file. The design keeps that from becoming a bottleneck:

- **One SQLite file per project** for events, labels and results, so projects never block each other's writes.
- A small **`catalog.db`** for project definitions, the job queue and approvals.
- **WAL mode** and a busy timeout, so dashboard reads don't block writes.
- **One writer per file**: incoming events go into an in-memory buffer and are written in small transactions (for example every 200 ms or 500 events). The API acknowledges an event only after its transaction commits.
- **Single instance only.** SQLite files must sit on a local disk, not a network file system.

---

## 5. Flows

### 5.1 Project creation

1. User enters a name, the problem type (classification), the allowed label values and the **primary metric** (accuracy by default; F1 or recall for imbalanced problems such as fraud).
2. User defines the **feature schema**: each feature's name and type (numerical or categorical).
3. User uploads **reference data**: features plus the correct label column, ideally the model's validation set.
4. User uploads the **current model**. In the sandbox, SentinelML generates the **reference predictions** and measures the **baseline metrics** on the labelled reference data.
   First-version stats typed in by the user are optional and shown as "user-provided" only.
5. To enable retraining, the user uploads a **training script** and a pinned `requirements.txt` (optional).
6. User sets monitoring options: batch size, maximum batch wait, thresholds (defaults in section 10).
7. SentinelML validates everything, registers the model as **version 1** in MLflow, and issues the project's **ingestion API key**.
8. Project becomes **Active**.

### 5.2 Event ingestion

1. The user's model service makes a prediction and responds to its caller immediately.
2. Asynchronously, it sends the event to `POST /api/projects/{project_id}/events`:

   ```json
   {
     "event_id": "txn-101",
     "model_version": "1",
     "prediction_time": "2026-11-23T11:30:00Z",
     "features": { "amount": 5000, "location": "India", "device": "Mobile" },
     "prediction": "Not Fraud"
   }
   ```

3. SentinelML validates the event against the schema, stores it, then acknowledges it.
4. Rejected events return an error with the reason. The sender retries or buffers; SentinelML never silently drops data.

### 5.3 Monitoring (shared worker pool)

1. Projects do not hold a thread while waiting for data.
2. The scheduler creates a monitoring job when a project has a **full batch**, or when the **maximum wait** has passed and the minimum batch size is reached.
3. The job joins a single queue. Any of the **5 workers** that is free takes the next job.
4. The worker computes, for that batch:

   | Computation | Method | Used for |
   |---|---|---|
   | **Data drift test** | PSI + KS (numerical) or chi-square (categorical), per feature | Decision: drifted features, data drift status |
   | **Distribution shift** | Jensen-Shannon divergence per feature, plus the average | Display only |
   | **Feature distributions** | KDE curves (numerical), category percentages (categorical), summary statistics | Display only: "Distribution Analysis" |
   | **Prediction drift** | PSI + chi-square on predictions, JS divergence, prediction distribution | Status (informational) and display |
   | **Performance** | Primary metric and others on labelled events, over a rolling window | Decision: performance status |

   KDE and JS divergence are computed and shown exactly as today, but they don't change any status or trigger retraining.
   The **reference** KDE curve and bins are computed **once per baseline** and cached, not recalculated every batch.
5. Results are saved, the dashboard updates, and alerts fire when needed.
6. The worker is released for the next job.

The monitoring workers never load the user's model: predictions arrive with the events, so drift checks need no model code.

### 5.4 Label upload

1. User uploads a CSV or calls the Labels API:

   ```csv
   event_id,correct_label
   txn-101,Fraud
   txn-102,Not Fraud
   ```

2. SentinelML matches each row to a stored event and reports: **matched, unknown event, duplicate, conflicting, invalid label**.
3. A performance job is queued for the affected batches and for the rolling performance window.
4. The dashboard shows metrics **with label coverage**, for example: "Accuracy 85% (200 of 1,000 predictions labelled)".

### 5.5 Alerting

Three independent signals, each with its own status:

| Signal | Healthy | Warning | Critical |
|---|---|---|---|
| Data drift | No drifted features | Some features drifted | Drifted share ≥ severe ratio |
| Prediction drift | Stable | Moderate shift | Significant shift (informational, never triggers retraining alone) |
| Performance | Drop smaller than warning threshold | Drop ≥ 3 points and statistically significant | Drop ≥ 5 points, significant, in 2 consecutive evaluations |

Performance is **Unknown** until the rolling window has at least 500 labelled events (see D2 and D3).
A performance drop with no data drift is still an alert.

### 5.6 Retraining

```text
Critical data drift  OR  critical performance
              │
              ▼
   Retraining enabled? ── No ──► Alert only
              │ Yes
              ▼
   Cooldown passed? ── No ──► Alert only
              │ Yes
              ▼
   Enough labelled recent events? ── No ──► "Waiting for labels"
              │ Yes                         (resumes when labels arrive)
              ▼
   Training job → sandbox container calls train(training_data, target_column, parameters)
              │
              ▼
   Old and new models evaluated in the sandbox on the SAME labelled holdout
              │
              ▼
   Candidate logged to MLflow as a new version (with both models' holdout metrics)
              │
     ┌────────┴────────┐
  Beats current      Does not
     │                  │
 "Pending approval"   "Rejected" (current model stays)
```

### 5.7 Approval, deployment and rollback

1. The user reviews the comparison on the dashboard: both models' metrics on the same holdout, data used, the alert that triggered it, and an **"Open in MLflow"** link to inspect or download the model files.
2. **Approve**: SentinelML moves the MLflow `production` alias to the new version.
3. The user's model service loads that version (on restart or controlled reload) and **reports** the version it now serves.
4. Only after that report is the version shown as **Deployed**.
5. New events carry the new model version. Batches never mix versions.
6. The project's reference baseline switches to the new version's baseline (see Rule R6).
7. **Rollback**: move the alias back to the previous version; the model service reloads it.

---

## 6. Project rules

### R1. Project definition
- One project monitors **one model** that predicts **one target**.
- Project names are unique within an instance.
- The feature schema is fixed after creation. Changing it requires a new reference baseline version.

### R2. Capacity
- **Maximum projects per instance: 5** (D1). Creating a 6th returns a clear error; archived projects don't count.
- **Monitoring workers per instance: 5**, shared by all projects. This limits concurrent batch analysis.
- **Sandbox jobs (training, predictions, importance): 1 at a time** per instance, in their own queue.
- When workers are busy, jobs wait in the queue in arrival order. The dashboard shows queue position.

### R3. Events
- Every event needs `event_id`, `prediction_time`, `model_version`, all schema features and `prediction`.
- `event_id` is unique per project. Re-sending an identical event is ignored; same ID with different data is rejected.
- Missing required features or wrong types are rejected with the reason.
- Events for a **paused** project are still stored, up to the storage cap.
- Storage is capped per project (D4). At 80% the dashboard warns; at the cap new events are rejected with HTTP 507 and a clear reason, never dropped silently.
- Raw events are deleted after the retention period (D4). Batch results, alerts and approvals are kept longer.

### R4. Batches
- Batch size: 100 to 5,000 events, default 500 (D2).
- A batch contains events from **one model version** only.
- Batches for one project are processed **in order, one at a time**. Two workers never process the same project together.
- If the batch does not fill within the maximum wait time, a smaller batch (at least the minimum) is analysed and flagged as "partial".

### R5. Labels
- Each label must match an existing `event_id` and use an allowed label value.
- One label per event. Corrections need an explicit "replace" action and are recorded.
- Performance status needs at least 500 labelled events in the rolling window (D2). Below that it shows "Unknown (n of 500 labels)".

### R6. Reference baseline
- Reference features and predictions must use the same schema and preprocessing as incoming data.
- Reference data needs at least 1,000 labelled rows; at most 20,000 are sampled for drift statistics (as today).
- Reference predictions are generated by SentinelML from the uploaded model (D6).
- After a new model is deployed, its baseline becomes the reference. The dashboard shows which baseline is in use.

### R7. Retraining
- **Disabled by default.** Enabling it requires a training script, the current model in MLflow and labelled data.
- The training script must expose:

  ```python
  def train(training_data: pandas.DataFrame, target_column: str, parameters: dict):
      """Return a fitted model with a predict(features_dataframe) method."""
  ```

- Models are stored as **MLflow models** (pyfunc format), built inside the sandbox. Version 1 is uploaded as a zipped MLflow model folder. Every version then loads the same way, in the sandbox and in the user's model service.
- User code and model files run **only in the sandbox container** (D5): never in the API or the monitoring workers.
- At most one training job per project, and one sandbox job per instance at a time.
- A cooldown (in batches) applies after every attempt, successful or not.
- Retraining requires at least 1,000 labelled recent events, plus a 30% holdout that is never used for fitting.
- The exact training and holdout rows are saved with the MLflow run, so results stay reproducible after raw events expire.

### R8. Promotion and deployment
- A candidate is eligible only if it beats the current model on the **same holdout** by at least the minimum improvement.
- Promotion always requires **manual approval** in this first version.
- "Approved" and "Deployed" are separate statuses. Deployment is confirmed only by the model service.
- The previous version is always kept for rollback.

### R9. Security
- Each project has its own ingestion API key. Dashboard access requires login.
- All traffic uses HTTPS.
- Uploaded models and scripts are treated as untrusted code.
- The MLflow UI requires login (MLflow's basic-auth mode or a login proxy). Users get read access; only SentinelML can register models and move aliases.
- Only send the features the model uses; avoid unnecessary personal data.

### R10. Failure visibility
- Every failure (ingestion, monitoring job, label upload, training, deployment) is shown on the project dashboard and logged.
- The dashboard never shows "Healthy" for a project that is paused, failed or not receiving data; it shows that state instead.

---

## 7. Statuses

| Object | Statuses |
|---|---|
| **Project** | Draft, Active, Paused, Failed, Archived |
| **Monitoring job** | Queued, Running, Completed, Failed |
| **Data drift / prediction drift** | Healthy, Warning, Critical |
| **Performance** | Unknown (not enough labels), Healthy, Warning, Critical |
| **Retraining request** | Requested, Waiting for labels, Training, Candidate ready, Rejected, Failed |
| **Approval** | Pending approval, Approved, Declined |
| **Deployment** | Not deployed, Awaiting deployment, Deployed, Deployment failed, Rolled back |
| **Model version** (MLflow) | Candidate, Production (alias), Archived |

---

## 8. Dashboard per project

A **project selector** in the header switches between projects. Everything below it is scoped to the selected project.

| Section | Today | In the multi-project version |
|---|---|---|
| **Header** | Start/Stop, Refresh, Inject Drift | Pause/Resume, Refresh. Demo traffic controls live outside SentinelML. |
| **1. Project Metrics** (was System Metrics) | Drift events, model version, current model, system status | Data drift status, prediction drift status, performance status, deployed model version, last event time, queue/backlog |
| **2. Global Charts** | Data drift, prediction drift, model performance | Same, plus performance over time with label coverage |
| **3. Feature Importance** | Permutation importance of active model | Same, per model version; computed in the sandbox |
| **4. Batch Metrics** | Selected batch details, including JS distribution shift and KDE / category distributions | Same, plus partial-batch flag and label coverage |
| **5. History** | Batch events | Same, plus alerts, retraining, approvals, deployments |
| **6. Labels** *(new)* | | Upload labels, upload results, coverage |
| **7. Models** *(new)* | | Version list with status and key metrics, comparison, approve, rollback, and an **"Open in MLflow"** link per version (files are viewed and downloaded in MLflow) |
| **8. Ingestion** *(new)* | | Events received, rejected events and reasons, backlog, API key |

---

## 9. Review: changes to the earlier design

These adjustments came out of reviewing the discussion:

| # | Earlier idea | Change | Reason |
|---|---|---|---|
| 1 | Thread pool of 5 = 5 active projects | Keep worker count and project limit as **two settings** | Idle projects don't use a worker; 5 workers can serve more projects |
| 2 | Run the uploaded training `.py` file in SentinelML | Run it in a **sandbox container** (D5), never in the API or monitoring pool | An uploaded script can run any code |
| 3 | Training needs only data and parameters | Also needs the **current model** in MLflow, a dependency list, and a fixed function contract | Old and new must be compared on the same holdout |
| 4 | First model's accuracy entered by the user | Mark as **user-provided**; compute SentinelML's own metrics when labelled data exists | Numbers measured on different data aren't comparable |
| 5 | Accuracy only escalates drift | **Performance is a separate signal** with its own alerts | A model can get worse with no input drift |
| 6 | Promote = update MLflow | Promote = move alias, then **wait for the model service to confirm** | Changing an alias doesn't reload a running model |
| 7 | Reference data fixed at creation | **Switch reference baseline** when a new version is deployed | Otherwise drift is measured against the old model's world |
| 8 | Queue for projects | Queue for **jobs**, plus bounded **event storage** with clear rejection | Events still arrive while workers are busy |
| 9 | Database choice | **SQLite only**: one file per project plus a catalog file, WAL mode, one writer per file, single instance | Keeps one simple embedded database while avoiding cross-project write contention |
| 10 | Global PSI as a drift indicator | Keep as a summary only; decisions use per-feature results | It's a simple average and can hide one badly drifted feature |
| 11 | SentinelML lets users download models | **Link to the MLflow UI** for each version; no download feature in SentinelML | MLflow already stores, displays and serves model files |
| 12 | Monitoring = PSI + KS / chi-square only | Also compute **JS divergence and KDE / category distributions**, display-only; cache the reference side | The dashboard shows them today; they explain *how* a feature changed |
| 13 | Load user models to compute predictions | Load models **only in the sandbox**; monitoring uses predictions sent with events | A model file (pickle) can run arbitrary code when loaded |

---

## 10. Decisions

### D1. Projects per instance: **5**

- Hard limit of 5 active projects, matching the 5 monitoring workers. In the worst case every project has a worker, so no project waits behind another.
- Sandbox jobs have a separate limit of 1, so a long training run never blocks monitoring.
- Why not more: SQLite and the single instance are the limit. More projects means more instances, each with its own data.

### D2. Batch size, batch wait and label minimum

| Setting | Default | Allowed | Why |
|---|---|---|---|
| Batch size | **500** events | 100 to 5,000 | PSI with 10 bins needs about 50 rows per bin; small batches caused false alarms in the demo |
| Maximum batch wait | **60 minutes** | 5 minutes to 24 hours | Low-traffic models still get checked at least hourly |
| Minimum partial batch | **100** events | | Below this, statistics are too noisy; the project shows "Insufficient data" instead |
| No data alert | **24 hours** without events | 1 hour to 7 days | A silent integration is a failure, not "Healthy" |
| Labels for performance status | **500** in the rolling window | 200 to 10,000 | At 500 labels, accuracy is known to about ±3 points |
| Rolling performance window | Last **5,000** labelled events, within **30 days** | | Recent enough to react, large enough to be stable |

### D3. Performance thresholds: absolute drop from SentinelML's own baseline

- Baseline: the **primary metric** measured by SentinelML on the labelled reference data (D6), never the user-typed value.
- **Warning:** drop of at least **3 points** (for example accuracy 0.86 → 0.83) and statistically significant.
- **Critical:** drop of at least **5 points**, significant, in **2 consecutive** evaluations.
- Significant means larger than 2 standard errors: binomial formula for accuracy (as the current code does), bootstrap for F1, precision and recall.
- Why absolute points and not a relative percentage: metrics are already on a 0 to 1 scale and points are easy to read. A relative rule misbehaves on low baselines (10% of an F1 of 0.20 is only 2 points).
- All thresholds are configurable per project.

### D4. Retention and storage cap

| Data | Kept for |
|---|---|
| Raw events and their labels | **30 days** |
| Training and holdout snapshots | With the MLflow run, as long as the model version exists |
| Batch results, alerts, approvals, deployments | **365 days** |
| Application logs | Rotated by size, as today |

- Per-project storage cap: **2 GB** (about 2 million events of roughly 1 KB). Warn at 80%; reject with HTTP 507 at 100%.
- A nightly cleanup deletes expired rows in small chunks, then reclaims space.
- On startup and hourly, SentinelML checks free disk space and alerts when it drops below 10 GB.
- High-traffic models (more than about 1 event per second) should send a **random sample** of events, for example 10%. Drift statistics stay valid on a random sample. Labels are only needed for the sampled events.

### D5. Sandbox: one Docker container per job

- A small separate **sandbox runner** service starts the containers. The API and monitoring workers never get access to Docker. Use rootless Docker for the runner where possible.
- Image per project: Python base plus the project's pinned `requirements.txt`. It is built once (with network), cached, and rebuilt only when requirements change.
- Every job runs with:
  - no network (`--network none`)
  - non-root user, read-only file system, all capabilities dropped, no privilege escalation
  - limits: 2 CPUs, 4 GB memory, process limit, 60-minute timeout for training, 10 minutes for predictions and importance
  - input data and model mounted read-only; one writable output folder
  - no secrets and no access to SentinelML's databases or MLflow
- The container writes its result (MLflow model folder, predictions, metrics) to the output folder. SentinelML validates it and logs it to MLflow.
- If Docker is unavailable, retraining and model-based features are **disabled** and the dashboard says so. User code never falls back to running inside SentinelML.

### D6. Reference predictions: generated by SentinelML

- At project creation the sandbox loads the uploaded model and predicts on the reference features. This guarantees the baseline comes from the exact model version being monitored.
- The same run measures baseline metrics on the labelled reference data (used by D3) and the initial feature importance.
- If the user also uploads predictions, SentinelML compares them. More than 1% disagreement blocks creation with a report, because it usually means the preprocessing differs between training and serving.
- After a new model is deployed, its reference predictions are generated the same way.
- Exception: a **monitoring-only** project (no model uploaded) may upload reference predictions. They are marked "user-provided", and retraining, feature importance and performance baselines are unavailable.

### MLflow access

- MLflow is optional and runs independently. Without it, projects use uploaded reference predictions
  for monitoring; uploaded models and registry-backed retraining require it.
- Each project has its own registered model, `sentinelml-<project-name>`.
- SentinelML builds a link per version, for example `<MLFLOW_UI_URL>/#/models/sentinelml-fraud/versions/3`, configured through one setting in `config.env`.

---

## 11. What can be reused from the current code

| Current module | Reuse |
|---|---|
| `drift_detector.py` | PSI, KS, chi-square, JS divergence and KDE, unchanged; add caching of the reference side per baseline |
| `monitor.py` | Split into scheduler, monitoring job and retraining orchestrator; made project-aware |
| `model_validator.py` | Comparison on the same holdout, moved into the sandbox; promotion becomes alias update + approval |
| `experiment_tracking.py` | MLflow logging, per-project registered models and alias handling |
| `api.py` | Endpoints gain a `{project_id}` prefix; new projects, events, labels, approvals APIs |
| `database.py` | Split into `catalog.db` and one SQLite file per project; schema extended with projects, events, labels, jobs, approvals, deployments |
| `simulate_production.py` | Kept as a **demo project** that sends events through the real ingestion API |
| `frontend/src/` | Same components, scoped by project; new Labels, Models and Ingestion sections |

---

## 12. Implementation notes

Refinements made while building and testing the design:

- **Event writes:** each ingestion request is written in one SQLite transaction and acknowledged after commit.
  Senders batch events (the demo model service sends up to 200 events every 0.5 s), which gives the same effect as a server-side buffer.
- **Performance evaluation cadence:** performance is evaluated once per analysed batch, over the rolling window of that
  model version. "Consecutive" in D3 therefore means consecutive batches. A newly deployed version starts with *Unknown*.
- **Label coverage per batch** is computed when the dashboard asks, so late labels show up immediately.
- **One open decision at a time:** no new retraining request is created while a candidate awaits approval or deployment.
- **Retraining data window:** recent events are taken from the first batch of the problem's streak
  (data drift or performance), newest first, at most `SENTINEL_RETRAIN_MAX_RECENT_EVENTS`.
- **New baseline:** a retrained version's baseline is the recent labelled data it was trained on, predicted by the candidate;
  its metrics are the candidate's holdout metrics.
- **Leftover events** of a version that is no longer monitored are analysed as a partial batch when there are enough,
  otherwise skipped after the maximum wait and recorded in the activity log.
- **Model formats:** v1 is uploaded as a zipped MLflow model folder. Candidates are saved by the sandbox as MLflow models
  (scikit-learn flavour when the model is a scikit-learn estimator, otherwise a pyfunc wrapper); the training script is
  stored with the model so pickled custom classes load again.
- **Sandbox mounts:** Docker mode mounts sub-folders of the data volume (`volume-subpath`); local mode uses bind mounts.
- **MLflow accounts:** managed by the external MLflow operator; SentinelML does not create or change them.
- **Log volume:** dashboard polling and successful event/label posts are not logged; everything else, and every failure, is.
