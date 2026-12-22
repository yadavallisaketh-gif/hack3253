"""The CellProof web server: one page and one health check."""

from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

VERSION = "0.1.0"
MODEL = "gemma-4-31b-it"

HOME_PAGE = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>CellProof</title>
  <style>
    body {
      margin: 0;
      min-height: 100vh;
      display: grid;
      place-content: center;
      padding: 1.5rem;
      box-sizing: border-box;
      text-align: center;
      font-family: system-ui, sans-serif;
      color: #17212b;
      background: #f7f8f6;
    }
    h1 { margin: 0; font-size: clamp(2.5rem, 10vw, 4.5rem); }
    p { margin: 0.75rem 0 0; font-size: 1.35rem; color: #46535f; }
  </style>
</head>
<body>
  <main>
    <h1>CellProof</h1>
    <p>No cell, no number.</p>
  </main>
</body>
</html>
"""


class HealthResponse(BaseModel):
    """What GET /api/health returns."""

    status: str
    version: str
    model: str


app = FastAPI(title="CellProof", version=VERSION)


@app.get("/api/health")
def health() -> HealthResponse:
    """Say that the server is up. This does not contact the model."""
    return HealthResponse(status="ok", version=VERSION, model=MODEL)


@app.get("/", response_class=HTMLResponse)
def home() -> str:
    """Show the home page."""
    return HOME_PAGE
