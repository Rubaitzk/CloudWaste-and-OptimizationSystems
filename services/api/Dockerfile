# syntax=docker/dockerfile:1
# Build context = repository root (see docker-compose.yml), so the image also gets db/ (migrations + maintenance helpers).
FROM python:3.12-slim
WORKDIR /app
COPY services/api/requirements.txt ./requirements.txt
ENV PIP_DEFAULT_TIMEOUT=300
RUN --mount=type=cache,target=/root/.cache/pip pip install --default-timeout=300 -r requirements.txt
COPY services/api/ ./
COPY db/ ./db/
ENV PYTHONUNBUFFERED=1
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --retries=3 CMD python -c "import urllib.request;urllib.request.urlopen('http://localhost:8000/health')" || exit 1
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
