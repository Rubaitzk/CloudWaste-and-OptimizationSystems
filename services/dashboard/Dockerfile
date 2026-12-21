# syntax=docker/dockerfile:1
# Build context = repository root (see docker-compose.yml), so the image gets libs/ and economics/.
FROM python:3.12-slim
WORKDIR /app
COPY services/dashboard/requirements.txt ./requirements.txt
ENV PIP_DEFAULT_TIMEOUT=300
RUN --mount=type=cache,target=/root/.cache/pip pip install --default-timeout=300 --upgrade pip==26.3.1 && pip install --default-timeout=300 -r requirements.txt
COPY services/dashboard/ ./
COPY libs/ ./libs/
COPY economics/ ./economics/
ENV PYTHONUNBUFFERED=1
EXPOSE 8501
CMD ["streamlit", "run", "app.py", "--server.port=8501", "--server.address=0.0.0.0", "--server.headless=true"]
