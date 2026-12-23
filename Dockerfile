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

RUN useradd --no-create-home appuser
USER appuser

# The filing's database is read-only. Runs go to a folder that the app may write to.
# On Render's free plan they are lost at each restart.
ENV RUNS_DB=/tmp/cellproof-runs.db

EXPOSE 8000

# No key is needed to start. Render sets PORT. Without it, the app uses 8000.
CMD ["sh", "-c", "exec uvicorn api.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
