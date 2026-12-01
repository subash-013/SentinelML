# SentinelML Adult-Income Demo

This example generates prediction traffic for a SentinelML project using an Adult-income model.

## Project Description

The demo prepares a reference dataset and model, serves predictions and generates traffic to exercise monitoring. It connects to a separately running SentinelML instance and MLflow server.

The staged scenario sends warning and critical batches through the normal monitoring pipeline, then stops at the retraining request. Labels are downloaded and uploaded manually, and eligible model candidates require manual approval.

### Key Features

- Prepare example project files from the public Adult dataset.
- Serve predictions and forward events to SentinelML.
- Generate staged drift or manual traffic adapted to the deployed model.
- Download or clear recorded labels through the controls.
- Poll MLflow for the approved production model.

**Built with:** Python, FastAPI, scikit-learn, Docker Compose and MLflow.

## Demo

A demo video has not been supplied. The [walkthrough](guide.md) describes the staged and manual scenarios.

## System Architecture

```mermaid
flowchart LR
    T[Traffic simulator] --> M[Model service]
    M -->|prediction events| S[SentinelML]
    M -->|load approved model| R[MLflow]
    T --> L[Labels CSV]
    U[User] -->|upload labels and approve| S
```

The simulator sends requests to the model service, which returns predictions and forwards events to SentinelML. MLflow supplies the approved model; the user uploads labels and reviews candidates in SentinelML.

## Getting Started

### Prerequisites

- Docker with the Compose plugin and access to the public Adult dataset.
- A running SentinelML instance and an accessible MLflow server.

### Setup

1. In this directory, copy and edit the configuration:

   ```bash
   cp demo.env.example demo.env
   ```

   Set a control token and the appropriate MLflow credentials. Configure SentinelML and MLflow as described in the [walkthrough](guide.md).
2. Prepare the example files:

   ```bash
   ./start.sh setup
   ```

3. Create the project in SentinelML using `demo-files/project-details.txt`, then add its project ID, API key and MLflow model name to `demo.env`.
4. Start the model service and traffic service in separate terminals:

   ```bash
   ./start.sh model-service
   ```

   ```bash
   ./start.sh traffic
   ```

Open [simulation controls](http://localhost:9906) and enter the control token. Press `Ctrl+C` in each service terminal to stop it. Logs go to the terminal and separate rotating files in `logs/`; see the [walkthrough](guide.md) for settings and Docker log rotation.

## Repository Structure

```text
sentinelml-demo/
├── demo/                 # Setup, model service and traffic simulator
├── tests/                # Demo tests
├── demo.env.example      # Configuration template
├── docker-compose.yml    # Independent services and storage
├── guide.md              # Full walkthrough
└── start.sh
```

Setup produces the files needed to create a SentinelML project. The model service and traffic generator run independently after the project is configured.
