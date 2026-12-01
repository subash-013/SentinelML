# SentinelML MLflow Example

This component runs an independent authenticated MLflow server for model tracking and registry operations.

## Project Description

SentinelML can use an external MLflow server to store model runs, artifacts and versions. This example provides a separately managed server with its own persistent Docker volume.

### Key Features

- Serve an authenticated MLflow tracking and model registry interface.
- Store the tracking database, authentication database and artifacts in a persistent volume.
- Configure credentials and network binding independently of SentinelML.

**Built with:** Python, MLflow, SQLite and Docker Compose.

## Demo

A demo video has not been supplied. See the [service guide](guide.md) for connection and maintenance details.

## System Architecture

```mermaid
flowchart LR
    C[MLflow clients] --> S[Authenticated MLflow server]
    S --> D[(SQLite databases)]
    S --> A[Artifact storage]
```

The server accepts MLflow client requests and stores its databases and artifacts in a Docker volume. It runs separately from SentinelML.

## Getting Started

### Prerequisites

- Docker with the Compose plugin.

### Setup

1. In this directory, copy and edit the configuration:

   ```bash
   cp mlflow.env.example mlflow.env
   ```

   Set an admin password of at least 12 characters and a unique server secret. Keep this file private.
2. Start the server:

   ```bash
   ./start.sh
   ```

Open [MLflow](http://localhost:9903). Press `Ctrl+C` to stop the server. Its data volume persists; logs go to the terminal and a rotating file in `logs/`. For log settings and access from other containers, see the [service guide](guide.md).

## Repository Structure

```text
sentinelml-mlflow/
├── server.py             # Authentication and MLflow startup
├── mlflow.env.example    # Configuration template
├── Dockerfile
├── docker-compose.yml    # Service and persistent volume
├── guide.md              # Connection and maintenance details
└── start.sh
```

The startup script launches the Compose service; the Python entry point configures MLflow authentication and storage before starting the server.
