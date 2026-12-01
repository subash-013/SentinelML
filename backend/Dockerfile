# One image for the API and sandbox runner.
# Build context: the repository root (see docker-compose.yml). Settings arrive as environment variables.
FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 SENTINEL_BASE_DIR=/app PYTHONPATH=/app/backend:/app MLFLOW_DISABLE_AGENT_HINT=1
COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt
COPY backend/sentinelml backend/sentinelml
COPY backend/sandbox backend/sandbox
CMD ["python", "-m", "sentinelml", "serve"]
