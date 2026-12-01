# SentinelML: model monitoring platform

SentinelML monitors production machine-learning models. Each **project** watches one model: your model service
sends it a copy of every prediction, SentinelML checks the inputs for **data drift** and the outputs for
**prediction drift**, measures **performance** once you upload the correct labels, raises alerts, and can
**retrain** the model with your own training script. A retrained candidate is offered for **manual approval**;
approval moves the model's `production` alias in **MLflow**, and your model service loads it.

One instance runs up to 5 projects (configurable). MLflow is an optional external integration.
The separately run [demo](../demo-setup/sentinelml-demo/README.md) contains an income model, model service and traffic generator.

| Layer | Technology |
|-------|------------|
| Dashboard | React 19 + TypeScript, Vite, TanStack Query, Plotly (served by nginx in Docker) |
| API and monitoring | Python 3.10+, FastAPI, pandas, SciPy |
| Model registry | Optional, independently managed MLflow server |
| Storage | SQLite: one catalog file plus one file per project |
| Isolation | Sandbox runner: user models and training scripts run in locked-down Docker containers |

The design and the reasoning behind every rule are in [multi_project_architecture.md](multi_project_architecture.md).

---

## Quick start

1. **Download** the repository.
2. **Edit** `config.env`. Change the dashboard password before exposing the system to a network.
3. **Run** the startup script:

```bash
./start.sh
```

When the system is ready the terminal shows:

```
System ready
  Dashboard:   http://localhost:9901   (sign in as admin)
  API:         http://localhost:9901/api
  Log file:    .../logs/sentinelml.log
```

Every line is shown in the terminal and written to the rotating log file. `Ctrl+C` stops SentinelML services.
Running `./start.sh` again recreates this stack's containers but keeps its volumes and existing projects.

**Requirements:** Docker with the Compose plugin (recommended), or Python 3.10+ and Node 20+ for local mode.
Without Docker the sandbox is unavailable, so retraining and generated reference predictions are disabled
(projects must upload reference predictions); monitoring still works.

### Optional external MLflow

Monitoring projects can use uploaded reference predictions without MLflow. To upload a model,
register versions or retrain, start your own MLflow server separately and set
`SENTINEL_MLFLOW_ENABLED=true`, `SENTINEL_MLFLOW_TRACKING_URL`, `SENTINEL_MLFLOW_PUBLIC_URL`
and the MLflow writer credentials in `config.env`. The tracking URL must be reachable from the
backend container; for a server on the Docker host use `host.docker.internal`, not `localhost`.
In local mode use the server's locally reachable address. SentinelML does not create MLflow accounts.
Existing MLflow data in the old SentinelML volume is not automatically migrated or deleted.

### What `start.sh` does

| Step | Docker mode | Local mode |
|------|-------------|------------|
| 1. Validate | `config.env` is parsed; all invalid or missing values are listed and the script stops | same |
| 2. Dependencies | builds the images | creates `backend/.venv`, `pip install`, `npm ci` (skipped when up to date) |
| 3. Database | `python -m sentinelml setup`: folders, generated secrets and SQLite schemas (idempotent) | same, locally |
| 4. Build | builds the sandbox base image | `npm run build`, sandbox base image when Docker is usable |
| 5. Launch | backend, sandbox runner and frontend | supervised API, sandbox runner when available, dashboard |

Docker without the script: `docker compose --env-file config.env up --build`.

---

## Using SentinelML for your own model

### 1. Create a project (dashboard → New project)

| Input | Required | Notes |
|-------|----------|-------|
| Reference data (CSV) | yes | Representative input rows **with the correct label column**, at least 1,000 rows (larger files are sampled to 20,000) |
| Label column, primary metric | yes | Metric: accuracy, precision, recall or F1; give the positive label for two-class precision/recall/F1 |
| Model (zip of an MLflow model folder) | optional | Requires external MLflow; registered as v1, with reference predictions generated in the sandbox |
| Reference predictions (CSV, `prediction` column) | without a model or available sandbox | Checked against the model when both are given (more than 1% disagreement fails the project) |
| Training script (`train.py`) + `requirements.txt` | for retraining | Must define `train(training_data, target_column, parameters)` returning a fitted model with `predict` |
| Settings, feature type overrides, training parameters, user-provided metrics | optional | User-provided metrics are shown as such and never used for decisions |

After sign-in, select a project from the list to open its dashboard. New installations start with an empty list.
The project ID identifies the ingestion URL and the API key authenticates it; the key is shown **once**.
Use the project sidebar to open one view at a time; **Overview** shows project metrics and recent critical activity.
The Events card reports recent receipt independently of batch analysis, with a configurable no-data threshold.
Use **Edit project** to change its name or description without changing its ID or MLflow model name.
Open **Project settings** in the sidebar to change thresholds. To delete a project, first archive it
(or delete it directly if it failed), then choose **Delete** and confirm. Deletion removes its SentinelML data,
but leaves its external MLflow model versions intact.
Feature types are inferred from the reference data (numbers are numerical, everything else
categorical) unless overridden. The schema is fixed after creation.

### 2. Send predictions from your model service

After answering its caller, your service sends a copy of each prediction (batched, in the background):

```bash
curl -X POST http://localhost:9901/api/projects/1/events -H "X-API-Key: sml_..." -H "Content-Type: application/json" \
  -d '{"events": [{"event_id": "txn-101", "producer_id": "payments-gateway", "model_version": 1, "prediction_time": "2026-11-23T11:30:00Z",
                   "features": {"amount": 5000, "country": "IN"}, "prediction": "Not Fraud"}]}'
```

Every event needs a unique `event_id`, the model version, an ISO-8601 time, all schema features (null means missing) and a
`producer_id` assigned by your trusted gateway, and a prediction that is one of the project's labels. Re-sending an identical event is ignored; the same ID with different content
is rejected. The response lists rejected events with the reason. See the separate demo's model service for a complete client.
SentinelML logs accepted counts by producer and shows retained event counts per producer in the project's Ingestion section.
The project API key authenticates the gateway; producer IDs are attribution metadata, not separate credentials. Authenticate
upstream model servers at the gateway and have the gateway assign IDs rather than trusting IDs supplied by callers.

Producer feedback also accepts the project API key:
- `GET /api/projects/{id}/monitoring-status` returns bounded batch, event-count,
  scheduler and retraining-readiness feedback, without model artifacts or credentials.
- `POST /api/projects/{id}/drift-preview` with `{"features": [{...}, ...]}` validates
  1–10,000 feature rows and evaluates data drift against the active baseline without
  storing events, issuing alerts or triggering training. Its status is a sample
  preview, not proof of what another mixed or partial batch will produce.

The independent simulator uses these endpoints for its repeatable warning-to-critical
demo. It still sends real predictions through ingestion and waits for real monitoring
results; production drift and retraining rules are unchanged.

### 3. Upload correct labels when they become known

Dashboard → **Labels** → CSV with `event_id,correct_label`, or the API:
`POST /api/projects/{id}/labels` with `{"labels": [{"event_id": "txn-101", "label": "Fraud"}]}` and the API key.
Unknown events, invalid labels, duplicates and conflicts are reported; correcting a label needs `replace`.

The project metrics show the latest rolling performance evaluation and when it was calculated. Each batch
separately shows its historical rolling snapshot and its current batch labels and metrics. Uploading labels
updates the latter; a new batch is needed to calculate another rolling performance snapshot.

The project Overview places **Project Metrics** and **Live traffic** side by side in a 65% / 35% layout,
stacking them on smaller screens. The area graph shows retained, accepted prediction events per
minute over the last hour, including events waiting for a batch. It excludes duplicate and rejected
submissions. **Receiving** means an event arrived within the last 60 seconds; otherwise the panel
shows **Idle** or **No traffic yet**. It follows the existing auto-refresh controls and shows when
refresh is paused or traffic cannot be loaded.

The header's critical-alert bell opens the **Critical alerts** page (`/alerts`) in the current browser
tab without a full reload, using the existing dashboard session. It shows retained critical activity from all projects,
including archived projects, with details, timestamps and older-alert pagination. Opening the page does
not acknowledge alerts: click an alert to open its project's exact **Batch metrics** view. It is
automatically marked viewed only after that batch loads successfully; failed or missing batches remain
unviewed. Alerts without a linked batch open project **History** and are acknowledged after it loads.
There is no per-alert mark-viewed button; **Mark all viewed** is available for bulk acknowledgement.
Viewed means acknowledged, not resolved; history is never deleted. Counts refresh every 10 seconds across open tabs. Viewed state
is shared by the instance's administrator and persists across sessions. Warning activity remains in
each project's **History** section.
The alerts page shares the dashboard's application header and system indicators. Its **Dashboard**
link navigates within the app without a full reload. Clicking the **SentinelML logo or name** always
returns to the main projects page in the current tab. Initial tab/session loading keeps a branded
loading shell visible rather than clearing the entire screen.

### 4. Deploy approved versions

Load `models:/<model name>@production` from MLflow (viewer account), reload when the alias moves, and report what you serve:
`POST /api/projects/{id}/deployments` `{"model_version": 2, "status": "deployed"}`. Monitoring switches to a version's
baseline only after this confirmation.

---

## How decisions are made

| Signal | Computed per batch | Healthy / Warning / Critical |
|--------|--------------------|------------------------------|
| Data drift | Per feature: PSI plus KS test (numerical) or chi-square (categorical); a feature drifts when PSI ≥ threshold **and** p < threshold | no drifted feature / some / at least 20% of features |
| Prediction drift | PSI and chi-square on the prediction distribution | informational, never triggers retraining |
| Performance | Primary metric over the last 5,000 labelled predictions (30 days), against SentinelML's own baseline | unknown below 500 labels; warning at a 3-point drop, critical at 5 points in 2 consecutive evaluations; drops within 2 standard errors are ignored |
| Display only | JS divergence, KDE curves, category shares, summary statistics, global PSI | — |

**Retraining** starts on critical data drift or critical performance when retraining is enabled, the cooldown (3 batches)
has passed, and no candidate awaits a decision. It waits until 1,000 labelled events exist since the problem began.
Training data = recent labelled events (70%) + a sample of the current baseline; the other 30% of recent events is the
holdout on which old and new models are both scored. A candidate at least 1 point better is offered for approval; otherwise
it is rejected and the current model stays.

**Statuses:** project draft / active / paused / failed / archived; model stage candidate / production / archived / rejected;
approval pending / approved / declined / not eligible; deployment not deployed / awaiting / deployed / failed / replaced /
rolled back; retraining requested / waiting for labels / training / candidate ready / rejected / failed.

---

## Configuration (`config.env`)

One SentinelML `KEY=VALUE` file; environment variables with the same name override it. Each key is
documented inline in the file. Sections:

| Section | Keys (prefix `SENTINEL_`) |
|---------|---------------------------|
| 1. Application & network | `ENVIRONMENT`, `RUN_MODE`, `STACK_NAME`, dashboard, API and sandbox ports; external `MLFLOW_ENABLED`, `MLFLOW_TRACKING_URL`, `MLFLOW_PUBLIC_URL`, `CORS_ORIGINS` |
| 2. Database | `DB_ENGINE` (sqlite), `DB_DIR`, `DB_AUTO_SETUP`, `DATA_DIR` |
| 3. Logging | `LOG_LEVEL`, `LOG_DIR`, `LOG_FILE`, `LOG_MAX_FILE_SIZE_MB`, `LOG_MAX_BACKUP_FILES` |
| 4. Secrets | `ADMIN_USERNAME/PASSWORD`, external `MLFLOW_ADMIN_USERNAME/PASSWORD`, `SECRET_KEY`, `SESSION_HOURS` |
| 5. Capacity | `MAX_PROJECTS` (5), `MONITORING_WORKERS` (5), `MAX_EVENTS_PER_REQUEST`, `MAX_UPLOAD_MB` |
| 6. Monitoring defaults | `BATCH_SIZE` (500), `MAX_BATCH_WAIT_MINUTES` (60), `MIN_PARTIAL_BATCH`, `NO_DATA_ALERT_HOURS`, PSI/KS/chi-square thresholds, `SEVERE_FEATURE_RATIO`, reference row limits |
| 7. Performance | `MIN_LABELS_FOR_PERFORMANCE`, window size/days, warning/critical drops, consecutive evaluations |
| 8. Retention | `EVENT_RETENTION_DAYS` (30), `RESULT_RETENTION_DAYS` (365), `PROJECT_STORAGE_CAP_MB` (2048), `MIN_FREE_DISK_GB` |
| 9. Retraining | minimum labelled events, recent/reference rows, holdout share, cooldown, minimum improvement |
| 10. Sandbox | `SANDBOX_ENABLED`, CPU, memory and timeouts per job |

Passwords must be at least 12 characters. Generated secrets (session key, sandbox token) live in `data/secrets` (mode 0600).

## Slack notifications

For each project, open **Slack notifications**, create a Slack incoming webhook for its desired channel, and save
the URL there. Use **Send test** to check connectivity and channel setup. The webhook is shown only while entering
it, is never returned by the API, and is stored in the server's `data/secrets` directory in a mode-0600 file,
not encrypted. Protect the server and its backups, and use HTTPS for dashboard access. Deleting the project removes
its webhook. The former `SENTINEL_SLACK_WEBHOOK_URL` environment setting is no longer used; configure each project
in the dashboard instead. Upgrading existing project databases requires schema migration; if
`SENTINEL_DB_AUTO_SETUP` is disabled, enable it for the upgrade before starting the updated backend.

Only alerts already marked critical and eligible for notification are sent; warnings and informational prediction
drift remain dashboard-only. New alerts are queued only while a webhook is configured, so earlier alerts are not
replayed. Delivery is saved with the activity and resumes after restart: up to five attempts, with delays of 5,
30, 120 and 600 seconds. Failed deliveries are shown in the project section and can be manually retried for the
same webhook. Replacing or disabling a webhook fails pending deliveries; alerts are never redirected to a different
webhook. Slack messages can be duplicated if Slack accepts one but the response is lost. Delivery history follows
activity retention, and the dashboard lists deliveries in pages of 20.

---

## Architecture

```
Your app ─► your model service ─► prediction to the app
                │   ▲ loads models:/<name>@production from MLflow, reports deployments
                ▼   │
SentinelML API ─► per-project SQLite (events, labels, batches, performance, activity)
  │  scheduler ─► shared pool of 5 monitoring workers (one job per project at a time, batches in order)
  │  retraining orchestrator ─► sandbox runner ─► one Docker container per job (no network, read-only, non-root, limits)
  │  model lifecycle ─► MLflow (runs, registry, production alias, files)
  └─ dashboard (nginx) ─► same sections for every project
```

SentinelML never loads a user model or runs user code itself; only the sandbox does. Pending events, results and
retraining requests live in SQLite and survive restarts; work interrupted by a restart is marked failed, never left hanging.

## Project structure

```
sentinelML/
├── config.env                 the single configuration file
├── start.sh                   one-command bootstrap (validate → install → provision → build → launch)
├── reset.sh                   factory reset: deletes all SentinelML and MLflow data (project IDs restart at 1)
├── clean.sh                   removes installed dependencies, build output and caches (data kept)
├── docker-compose.yml         sandbox-runner, backend and frontend
├── scripts/supervisor.py      runs start.sh steps and services; terminal + rotating log file
├── backend/
│   ├── Dockerfile             one image for all Python services (build context: repository root)
│   ├── sentinelml/            the platform package
│   │   ├── settings.py, logging_setup.py, errors.py, secrets_store.py, auth.py
│   │   ├── database.py, catalog_database.py, project_database.py    SQLite storage
│   │   ├── projects.py, schema.py, baselines.py                     project creation and reference baselines
│   │   ├── ingestion.py, labels.py                                  events and labels
│   │   ├── scheduler.py, monitoring_job.py, drift_detector.py, performance.py, metrics.py
│   │   ├── retraining.py, model_lifecycle.py, model_registry.py     retraining, approval, deployment, MLflow
│   │   ├── sandbox_client.py, sandbox_runner.py                     isolated execution
│   │   ├── alerting.py, maintenance.py, dashboard_views.py, platform.py
│   │   └── api/                                                     HTTP routes
│   ├── sandbox/               sandbox image: Dockerfile, sandbox_job.py, model_wrapper.py
│   └── tests/                 pytest suite
├── frontend/                  React dashboard (src/components, src/lib) and nginx config
└── docs/                      architecture, requirements, dashboard design
```

## Operations

- **Logs:** `logs/sentinelml.log` (local mode) or the `logs` volume plus Docker's own rotation (Docker mode);
  size and backups from `config.env`. High-frequency event/label posts and dashboard polling are only logged when they fail.
- **Tests:** `cd backend && .venv/bin/python -m pytest` (add `SENTINEL_TEST_DOCKER=1` to include a real sandbox container);
  `cd frontend && npx vitest run`.
- **Reset (factory fresh):** `./reset.sh` stops SentinelML, removes its data and log volumes, leftover containers
  and local `data/`/`logs/` folders, and wipes the MLflow stack in `demo-setup/sentinelml-mlflow` (registered models, versions,
  runs, artifacts) before restarting MLflow empty. Afterwards project IDs start at 1 and model versions at v1.
  It asks you to type `RESET`; options: `--yes`, `--keep-logs`, `--keep-mlflow`, `--mlflow-dir DIR`.
  `config.env`, `mlflow.env` and images are kept. Run `./start.sh` afterwards. There is no undo.
- **Clean dependencies:** `./clean.sh` removes `backend/.venv`, `frontend/node_modules`, `frontend/dist` and Python,
  test and lint caches (`__pycache__`, `.pytest_cache`, `.ruff_cache`, `.mypy_cache`, `*.tsbuildinfo`). Data, logs and
  `config.env` are kept. It asks you to type `CLEAN`; options: `--yes`, `--dry-run` (list only) and `--images` (also stop
  the stack and remove its built Docker images; volumes kept). It refuses while `./start.sh` is still running locally.
  `./start.sh` reinstalls everything. The demo and MLflow folders have their own `clean.sh` with the same options.
- **Security:** change all passwords, put the dashboard, API and MLflow behind HTTPS (a reverse proxy) before network use,
  and send only the features your model uses. The sandbox runner has access to the Docker socket; it starts only
  containers from its own images, with the restrictions above.
