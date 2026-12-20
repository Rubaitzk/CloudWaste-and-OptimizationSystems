# syntax=docker/dockerfile:1
# Build context = repository root (see docker-compose.yml), so the image also gets db/ (migrations + maintenance helpers).
FROM python:3.12-slim
WORKDIR /app
COPY services/worker/requirements.txt ./requirements.txt
ENV PIP_DEFAULT_TIMEOUT=300
RUN --mount=type=cache,target=/root/.cache/pip pip install --default-timeout=300 -r requirements.txt
COPY services/worker/ ./
COPY db/ ./db/
ENV PYTHONUNBUFFERED=1
CMD ["python", "worker.py"]
