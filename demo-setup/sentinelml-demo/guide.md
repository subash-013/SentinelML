# Independent Adult-income demo

The demo is separate from SentinelML and MLflow. Setup prepares files; it does
not create projects or submit labels. Docker Compose is required.

## Manual walkthrough

1. Start [MLflow](../sentinelml-mlflow/README.md). For containers on the same
   host to reach it, set `MLFLOW_BIND_HOST=0.0.0.0` and restrict access to
   trusted networks. Use HTTPS for network exposure.
2. In SentinelML's `config.env`, enable MLflow, set its tracking URL to
   `http://host.docker.internal:9903`, public URL to `http://localhost:9903`,
   and writer credentials to match MLflow. Start SentinelML with `./start.sh`.
3. Copy `demo.env.example` to `demo.env` if needed. Set `DEMO_CONTROL_TOKEN`
   to a unique secret and set MLflow read credentials. Existing installations
   should add `DEMO_PROJECT_ID`, `DEMO_PROJECT_API_KEY`, and
   `DEMO_MLFLOW_MODEL_NAME` to `demo.env`; leave them blank for setup.
4. Run `./start.sh setup`. It downloads the public Adult dataset and writes
   `demo-files/reference.csv`, `model.zip`, `train.py`, `requirements.txt`,
   and `project-details.txt`. It refuses to overwrite an existing set; move
   existing files elsewhere before preparing another one. If setup fails after
   writing some files, move the partial files aside before retrying.
5. Sign in at `http://localhost:9901`, choose **New project**, and enter the
   values from `demo-files/project-details.txt`. Upload the four files, enable
   automatic retraining, and enter the batch size and JSON options there.
   Wait for project setup to complete. Save the project ID and API key shown
   once; if the key is lost, regenerate it from the project dashboard.
6. Open the project and its **Models** section; copy the MLflow model name.
   Set the three `DEMO_PROJECT_*` / `DEMO_MLFLOW_MODEL_NAME` values in
   `demo.env`. Keep the API key private. Ensure the demo's MLflow account can
   read that model.
7. Run `./start.sh model-service` and, in another terminal,
   `./start.sh traffic`. The model service acts as a gateway for two simulated
   upstream model-server identities configured by `DEMO_PRODUCER_IDS`. IDs must
   be unique; the gateway alternates them on `/predict`, returns the selected
   `producer_id` in its response, and forwards it with the event to SentinelML.
   The demo reuses one loaded model artifact for both logical producers; it does
   not start two additional model-server containers. Open `http://localhost:9906`,
   enter the control token, start traffic and later inject drift. The dashboard's Events card shows
   whether events were received recently; it does not prove a producer is
   healthy or that analysis has finished. The demo status refreshes every five seconds while the
   page is visible after a successful connection. Its counters reset when the traffic service
   restarts, while the labels file remains on disk. The page does not store the control token.
8. Use **Download labels CSV** in the demo controls, then upload it manually
   under the project's **Labels** section when desired. The simulator appends
   labels to `demo-files/labels-project-<ID>.csv` after successful predictions;
   it never sends them to SentinelML. Events may still be buffered, so retry
   labels reported as unknown after delivery. Re-uploading the entire file can
   report duplicates. **Clear labels** (with confirmation) deletes every label
   recorded so far; recording restarts from the next prediction. The file is also
   cleared automatically when traffic starts against a project that has no events
   yet (for example after `reset.sh`). Simulated drift includes artificial label changes.
9. After enough labelled events and a qualifying signal, SentinelML can
   retrain. Review a candidate and approve it manually. Approval updates the
   MLflow production alias; the model service reloads and reports deployment.
   Eligibility and improvement thresholds mean a candidate is not guaranteed.

## Repeatable warning-to-critical walkthrough

The simulation controls have two modes. **Staged demo** shows only the staged-demo
button; **Manual traffic** shows a Start/Stop traffic button and an Inject/Reset drift
button. Each button toggles (it becomes Stop or Reset while active), and the mode cannot
be switched while a simulation is running. Select **Staged demo** and use **Start staged demo**. This requires the updated SentinelML producer-feedback
API, an active project with its initial model and reference uploaded, retraining
enabled, and the deployed model matching the monitoring baseline. The MLflow
registry and sandbox must be available. Stop other producers first and finish any
partial batch, pending candidate or previous retraining workflow; cooldown still
applies. Nothing clears project history or changes detection/approval thresholds.

The simulator previews complete, labelled Adult rows against the actual baseline,
selects one warning batch and one critical batch, then sends them through the
normal `/predict` gateway. It waits for the real warning result before sending
critical traffic. Critical traffic continues for enough full batches to record
at least the configured minimum number of retraining labels. Monitoring feedback,
not a timer or forced status, confirms each stage and the matching retraining
request. Stage isolation errors, changed versions, unavailable services, or a
120-second feedback timeout stop the scenario visibly. Scenarios are bounded to
20,000 events and batch sizes of 100–10,000.

At **awaiting labels**, traffic stops. Download the CSV and upload it in
SentinelML's **Labels** section. Training and holdout evaluation then run through
the normal pipeline. Review an eligible candidate in **Models**, where SentinelML
prompts for approval. Labels are never submitted automatically, and the simulator
never approves or promotes models. A rejected/failed candidate remains so and ends
the scenario.

The staged demo stops traffic once the retraining request exists. After you upload
labels, approve the candidate and the model service has loaded it from MLflow, use
**Start manual traffic**.

**Manual traffic adapts to the deployed model.** On every start, the simulator asks
the model service which MLflow version it serves, checks that SentinelML monitors that
same version, and previews candidate populations against that version's real baseline
with `drift-preview`: the original pool, the drifted pool and (when saved) the staged
demo traffic a retrained model learned from. It sends the healthiest population SentinelML
rates **healthy**, in whole batches, and replaces a batch with a mix SentinelML rates
**warning** with probability `DEMO_WARNING_BATCH_PROBABILITY` (default `0.2`; `0`
disables warnings). If the model service starts serving another version while traffic
runs, sending pauses and the traffic is refitted to the new model. If no population is
healthy, or SentinelML is not yet monitoring the served version, traffic waits and the
controls page explains why. **Inject drift** still sends the drifted pool; **Reset
drift** returns to the fitted traffic.

Once warning, critical and the retraining request have actually been observed,
the exact labelled traffic batches and verification metadata are saved under
`demo-files/staged-scenario/` as `warning.csv`, `critical.csv`, and `manifest.json`.
They survive container recreation. Later staged runs verify their checksums and
preview them again against the current baseline before reusing them; incompatible
batch sizes or baselines cause recalibration, not fabricated success. Each replay
creates new event IDs and appends the matching labels to the current project's
CSV. Keep the saved traffic with the original initial model/reference upload
files for fresh-project demos. A fresh project means no events/history, **not**
an untrained or missing initial model. Restarting the traffic service interrupts
an active scenario; it does not automatically resume it or erase previous events.
If enough labels already exist in the affected period, SentinelML can start training
immediately; the scenario accepts the genuine training, candidate-ready or rejected
outcome instead of incorrectly insisting that every run must wait for labels.

The SentinelML project key authenticates the gateway. In production, the gateway
must authenticate each upstream server and assign its producer ID from that
trusted identity; do not accept a caller-provided ID without verification.
SentinelML logs accepted event counts by producer and shows retained counts in
the project's Ingestion section.

Each command recreates only its named Compose service, without deleting
volumes or other projects' containers. An old container owned by a different
Compose project may still cause a name conflict; inspect it before removing
or renaming it. The demo data volume is separate from MLflow and SentinelML.
The host `demo-files` directory contains generated data and may contain
root-owned files when Docker runs containers as root.

Logs use timestamp, severity and component fields and go to the terminal and
separate rotating files (`setup.log`, `model-service.log` and `traffic.log`)
in `DEMO_LOG_DIR` (default `./logs` on the host). Set `DEMO_LOG_LEVEL`
(`DEBUG`, `INFO`, `WARN`, `ERROR` or `FATAL`), `DEMO_LOG_MAX_FILE_SIZE_MB`
and `DEMO_LOG_MAX_BACKUP_FILES` in `demo.env`; defaults are `INFO`, 10 MB
and 5 backups. Docker also retains rotating JSON logs
(`DEMO_LOG_MAX_SIZE`, `DEMO_LOG_MAX_FILES`). Treat logs as sensitive; configured
demo credentials are redacted, but arbitrary data is not guaranteed to be.
Model predictions are available
at `POST http://localhost:9904/predict`. The example services are intended
for trusted local environments, not unprotected public exposure.

To remove caches (`__pycache__`, `.pytest_cache`, `.ruff_cache`, `.mypy_cache`, any local `.venv`), run
`./clean.sh` (type `CLEAN` to confirm, or pass `--yes`; `--dry-run` only lists). The libraries live in the
Docker image; `--images` also stops this stack and removes the images it built. `demo.env` and `demo-files/` (datasets, model, labels) are kept.
Run `./start.sh` to rebuild.
