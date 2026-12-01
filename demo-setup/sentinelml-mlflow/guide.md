# Independent MLflow server

This is a separate example service, not part of SentinelML's startup.
Install Docker Compose, copy `mlflow.env.example` to `mlflow.env`, and set the
admin password and a random server secret. Run `./start.sh`; the UI is at
`http://localhost:9903`. The default binds to localhost. To reach it from the
separate Docker containers via `host.docker.internal`, set `MLFLOW_BIND_HOST=0.0.0.0`
and restrict network access; use HTTPS before exposing it.

MLflow's auth database persists in its own Docker volume. Changing a password
in `mlflow.env` after the account was created does not change the stored
password; manage the account through MLflow. Its volume is separate from the
old SentinelML volume: existing registry data is not automatically migrated.
Stopping SentinelML or the demo does not stop MLflow.
Logs use timestamp, severity and component fields and go to the terminal and
`mlflow.log` in `MLFLOW_LOG_DIR` (default `./logs` on the host).
Set `MLFLOW_LOG_LEVEL` (`DEBUG`, `INFO`, `WARN`, `ERROR` or `FATAL`),
`MLFLOW_LOG_MAX_FILE_SIZE_MB` and `MLFLOW_LOG_MAX_BACKUP_FILES` in `mlflow.env`;
defaults are `INFO`, 10 MB and 5 backups. Docker also retains rotating JSON logs
(`MLFLOW_LOG_MAX_SIZE` and `MLFLOW_LOG_MAX_FILES`). Configured admin password
and server secret are redacted; treat logs as sensitive because arbitrary data
is not guaranteed to be redacted.
Starting again recreates only this Compose project's service container and
preserves its volume. The MLflow admin password must be at least 12 characters.

To remove caches (`__pycache__`, `.pytest_cache`, `.ruff_cache`, `.mypy_cache`, any local `.venv`), run
`./clean.sh` (type `CLEAN` to confirm, or pass `--yes`; `--dry-run` only lists). The libraries live in the
Docker image; `--images` also stops this stack and removes the images it built. `mlflow.env` and the MLflow data volume are kept.
Run `./start.sh` to rebuild.
