FROM python:3.12-slim
WORKDIR /app
RUN pip install --no-cache-dir 'mlflow[auth]>=3.17,<4'
COPY server.py .
CMD ["python", "server.py"]
