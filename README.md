# SentinelML

A model observability platform that monitors the behavior of your deployed machine-learning models, alerts you when their data or performance changes, retrains them when necessary, and promotes new models through a manual approval process.

## Project Description

### Why SentinelML

It is easy to think the work is finished once a machine-learning model is deployed and running. But real-world behavior changes over time, and the data a model receives can move away from the patterns it was trained on. As a result, a model that once performed well may become less reliable. These changes can be difficult to notice, especially when the correct outcomes arrive later. SentinelML was built to help teams identify changes and respond before relying on an outdated model.



### How SentinelML Works

SentinelML brings model monitoring, insights and retraining into one place. Each model has its own project, where SentinelML analyzes live prediction data against reference data. Its dashboard shows changes in input features and predictions, batch results, trends and alerts, helping users understand how the model behaves over time. When matching labels are uploaded, it also measures model performance.

For projects with retraining enabled, critical data drift or a critical performance decline can trigger retraining. Once enough labelled events are available, SentinelML runs the project's own training script in an isolated sandbox and evaluates the candidate against the current model. Eligible candidates are presented for manual approval. Once approved, the candidate is promoted in MLflow, and the production serving system can update to the approved model from the registry.

### Key Features

- Detect changes in input data and predictions against a reference dataset.
- Track classification performance when matching labels are available.
- Explore insights into feature distributions, prediction trends and model performance through dashboard charts and batch results.
- Review alerts, labels and model versions in one dashboard.
- Send optional critical alerts to a project's Slack channel.
- Retrain with user-provided training scripts and evaluate candidates in isolated Docker containers.
- Review eligible candidates and approve promotion through the external MLflow registry.

**Built with:** Python, FastAPI, pandas, SciPy, scikit-learn, SQLite, React, TypeScript, Vite, Plotly, nginx, Docker and MLflow.

<!-- ## Demo

[TO BE PROVIDED: demo video link]

The demo uses a simulated Adult-income model and traffic generator (see [Demo Setup](#demo-setup)). It sends a warning batch and then a critical batch until SentinelML requests retraining. After the recorded labels are uploaded, SentinelML trains and evaluates a candidate, the candidate is approved for promotion in the dashboard, and the model service loads the new MLflow version and continues serving traffic. -->

## System Architecture

![SentinelML architecture showing internal components and external integrations](docs/images/architecture.svg)

The dashed boundary contains SentinelML's components in Docker mode, including temporary sandbox job containers. Components outside it are external. Prediction events reach SentinelML through nginx, while the sandbox runner uses the host Docker engine to create job containers.

| Component | Responsibility |
|-----------|----------------|
| FastAPI backend | Provides the API and coordinates monitoring, alerts and retraining. Its scheduler and monitoring workers analyze batches, while its model lifecycle logic manages candidates and approvals; these are backend functions, not separate services. |
| SQLite databases | One catalog database plus one database per project, holding events, labels, batch results and alerts. |
| React dashboard and nginx | The dashboard displays project insights and supports approvals. In Docker mode, nginx serves it and proxies API requests to the backend. |
| Sandbox runner | Queues jobs, prepares images and asks the Docker engine to start a container for each job. It processes one job at a time and tracks its result. |
| Sandbox job container | A temporary container that isolates uploaded models and training scripts from the rest of the system, reducing their access to system data and resources. It runs without network access, with a read-only filesystem and resource limits, and is removed after the job. |
| User (external) | Signs in to the dashboard to create projects, upload labels and review candidates for approval. |
| Model services and gateway (external) | Model services serve predictions. A gateway can collect their prediction events and forward them using a project API key, identifying the source with each event's `producer_id`. Serving systems can load the approved `production` version from MLflow. |
| Docker engine (external) | Host infrastructure used by the sandbox runner to build images and create job containers. Job containers run alongside the runner, not inside it. |
| MLflow (external) | Stores model artifacts and versions and tracks the `production` alias. It is operated separately from SentinelML. |
| Slack (external) | Receives critical alerts through a per-project incoming webhook. |

The gateway is an integration pattern, not a component SentinelML provides or requires. In production, the gateway should authenticate upstream services and assign trusted producer IDs; SentinelML does not verify each producer's identity from the ID alone. The [demo setup](#demo-setup) simulates two producer identities through one model service and provides a separate MLflow server.

## Getting Started

### Prerequisites

- Docker with the Compose plugin.
- Python 3.10 or later, used by the startup supervisor.

Running without Docker disables the sandbox, so retraining is unavailable. The [usage guide](docs/usage.md) describes local mode and its additional requirements.

### Setup

1. Clone the repository and enter it:

   ```bash
   git clone https://github.com/subash-013/SentinelML.git
   cd sentinelML
   ```

2. Create the configuration from the example:

   ```bash
   cp config.env.example config.env
   ```

   Set `SENTINEL_ADMIN_PASSWORD` to at least 12 characters. Set the `SENTINEL_MLFLOW_*` values only if you use MLflow. Keep `config.env` private.

3. Start SentinelML:

   ```bash
   ./start.sh
   ```

   The script validates the configuration, builds the images, provisions the databases and starts the services. Startup is complete when the terminal prints `System ready`. Press `Ctrl+C` to stop the services.

4. Open the dashboard at <http://localhost:9901> and sign in as `admin`. To verify the API:

   ```bash
   curl http://localhost:9901/api/health
   ```

   A healthy system returns `{"status":"ok"}`.

Logs go to the terminal and to a rotating file, `logs/sentinelml.log` by default. Cleanup and `./reset.sh`, which permanently deletes all data, are described in the [usage guide](docs/usage.md).

## Demo Setup

A real deployment needs a live model, production traffic and delayed labels, so the demo simulates them. It uses the public Adult-income dataset and runs as two independent components under [demo-setup/](demo-setup), each with its own configuration, launcher and documentation. Neither is part of SentinelML's startup.

| Service | Role in the demo | Documentation |
|---------|------------------|---------------|
| MLflow server | Authenticated registry that holds the income model and its versions. Port 9903. | [README](demo-setup/sentinelml-mlflow/README.md), [guide](demo-setup/sentinelml-mlflow/guide.md) |
| Setup | Downloads the dataset and generates the reference data, model, training script and project details used to create the SentinelML project. | [README](demo-setup/sentinelml-demo/README.md), [guide](demo-setup/sentinelml-demo/guide.md) |
| Model service | Serves `/predict` on port 9904, forwards each event to SentinelML and reloads the `production` model when MLflow changes. | [README](demo-setup/sentinelml-demo/README.md), [guide](demo-setup/sentinelml-demo/guide.md) |
| Traffic simulator | Controls on port 9906. Sends staged or manual traffic, simulates drift and records labels in a CSV for manual upload. | [README](demo-setup/sentinelml-demo/README.md), [guide](demo-setup/sentinelml-demo/guide.md) |

The flow is:

1. Start the MLflow server and connect SentinelML to it through `config.env`.
2. Run the demo's `setup` command and create a SentinelML project from the generated files.
3. Add the project ID, API key and model name to the demo configuration, then start the model service and the traffic simulator.
4. In the simulator controls, run the staged demo. It sends a warning batch and then a critical batch, and stops when retraining is requested.
5. Download the recorded labels, upload them in SentinelML, and approve the resulting candidate. The model service loads the new version; manual traffic then adapts to it.

The two simulated producer identities share one model service and one model artifact; they are not separate model servers. Labels are never submitted, and models are never approved, automatically. See the [demo walkthrough](demo-setup/sentinelml-demo/guide.md) for commands, credentials and the complete staged scenario.

## Repository Structure

```text
sentinelML/
├── backend/               # API, monitoring, retraining and sandbox code
│   ├── sentinelml/        # Application package
│   ├── sandbox/           # Code that runs inside sandbox containers
│   └── tests/             # Backend tests
├── frontend/              # React dashboard and nginx configuration
├── scripts/               # Startup supervisor
├── docs/                  # Usage guide and architecture documents
├── demo-setup/
│   ├── sentinelml-demo/   # Dataset setup, model service, traffic simulator
│   └── sentinelml-mlflow/ # Standalone MLflow server
├── config.env.example     # Configuration template
├── docker-compose.yml
├── start.sh
├── clean.sh
└── reset.sh
```

The backend owns all monitoring and model-lifecycle logic and exposes it through an API; the frontend only consumes that API. User code is isolated in the sandbox, and the demo components talk to SentinelML and MLflow only over the network, which keeps them separable from the main system.

- **`backend/`:** `sentinelml/` contains the API routes, ingestion, drift detection, performance metrics, scheduling, retraining and model lifecycle, alerting and persistence. `sandbox/` contains the job code executed inside containers, and `tests/` covers settings, drift detection, ingestion, API flows, the sandbox and Slack alerts.
- **`frontend/`:** The React and TypeScript dashboard, built with Vite and served by nginx in Docker.
- **`scripts/`:** `supervisor.py` runs the startup steps and writes the shared log output used by `start.sh`.
- **`docs/`:** The [usage guide](docs/usage.md) and the [multi-project architecture](docs/multi_project_architecture.md) document.
- **`demo-setup/`:** The simulated environment described above.
- **`start.sh`, `clean.sh`, `reset.sh`:** Start the system, remove dependencies and caches, and delete all stored data.
