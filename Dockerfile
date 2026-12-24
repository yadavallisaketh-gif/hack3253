# Stage 1: build the interface. Nothing of Node is in the final image.
FROM node:22-slim AS web

WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

# Stage 2: the app that is hosted.
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY core/ core/
COPY engine/ engine/
COPY api/ api/
# Only the files the app reads. .dockerignore keeps everything else out.
COPY data/ data/
# The final test result, for the Results page. Until final.json exists, the page says "Not measured yet".
COPY eval/results/ eval/results/
COPY --from=web /web/dist web/dist

RUN useradd --no-create-home appuser
USER appuser

# The filing's database is read-only. Runs go to a folder that the app may write to.
# On Render's free plan they are lost at each restart.
ENV RUNS_DB=/tmp/cellproof-runs.db

EXPOSE 8000

# No key is needed to start. Render sets PORT. Without it, the app uses 8000.
CMD ["sh", "-c", "exec uvicorn api.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
