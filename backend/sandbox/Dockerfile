# Base image for sandbox jobs. Projects add their own requirements.txt on top (see sentinelml/sandbox_runner.py).
FROM python:3.12-slim
RUN pip install --no-cache-dir "mlflow-skinny==3.17.2" "pandas>=2.2" "numpy>=1.26" "cloudpickle>=3.0" "scikit-learn>=1.5" "skops>=0.13"
COPY sandbox_job.py model_wrapper.py metrics.py /opt/sentinel/
ENV PYTHONPATH=/opt/sentinel HOME=/tmp MLFLOW_DISABLE_AGENT_HINT=1 GIT_PYTHON_REFRESH=quiet
WORKDIR /tmp
USER 10001:10001
CMD ["python", "/opt/sentinel/sandbox_job.py"]
