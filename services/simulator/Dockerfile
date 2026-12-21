# syntax=docker/dockerfile:1
# Build context = repository root (see docker-compose.yml), so the image gets libs/.
FROM python:3.12-slim
WORKDIR /app
COPY services/simulator/requirements.txt ./requirements.txt
ENV PIP_DEFAULT_TIMEOUT=300
RUN --mount=type=cache,target=/root/.cache/pip pip install --default-timeout=300 --upgrade pip==26.3.1 && pip install --default-timeout=300 -r requirements.txt && pip uninstall -y setuptools wheel pip
COPY libs/ ./libs/
COPY services/simulator/ ./
ENV PYTHONUNBUFFERED=1
ENTRYPOINT ["python", "simulator.py"]
