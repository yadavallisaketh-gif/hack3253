"""The CellProof web server. It answers questions and shows the evidence for them."""

import json
import logging
from functools import cached_property
from pathlib import Path
from threading import Lock
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

from api.home_page import HOME_PAGE
from api.limits import Limiter, visitor_of
from api.schemas import (
    AskRequest,
    CellDetail,
    DocumentView,
    ErrorResponse,
    Example,
    HealthResponse,
    RunView,
)
from core.ids import parse_cell_id
from engine.answer import answer_question
from engine.answer_models import Answer
from engine.filing import DATABASE, REGISTRY, ROOT, Filing, filing_ids, load_filing
from engine.model_client import (
    SERVICES,
    GeminiClient,
    ModelClient,
    ModelServiceError,
    default_client,
    model_order,
)
from engine.runs import RunStore
from engine.saved_answers import SAVED_ANSWERS, load_saved
from engine.wording import cell_label

log = logging.getLogger(__name__)

VERSION = "0.4.0"
MODEL = GeminiClient().model  # asked first unless MODEL_ORDER says otherwise
PAGES = ROOT / "data" / "pages"
WEB = ROOT / "web" / "dist"
EVAL_RESULT = ROOT / "eval" / "results" / "final.json"
_CODES = {404: "not_found", 405: "method_not_allowed"}


class ApiError(Exception):
    """An error with a code for the interface and a plain sentence for the person."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


class Library:
    """The filings, read once each. The database is only ever opened read-only."""

    def __init__(self, database: Path, registry: Path, pages: Path) -> None:
        self.database, self.registry, self.pages = database, registry, pages
        self._loaded: dict[str, Filing] = {}
        self._lock = Lock()

    @cached_property
    def ids(self) -> list[str]:
        return filing_ids(self.database)

    def filing(self, doc_id: str) -> Filing:
        if doc_id not in self.ids:
            raise ApiError(404, "unknown_document", "There is no filing with this id.")
        with self._lock:
            if doc_id not in self._loaded:
                self._loaded[doc_id] = load_filing(doc_id, self.database, self.registry)
            return self._loaded[doc_id]

    @cached_property
    def examples(self) -> dict[str, list[Example]]:
        """The example questions of each filing, as the registry lists them."""
        entries = json.loads(self.registry.read_text(encoding="utf-8"))
        return {e["id"]: [Example(**one) for one in e.get("examples", [])] for e in entries}

    def page_image(self, doc_id: str, pdf_page: int) -> Path | None:
        """Return the image of a page. Only a known filing and its own page numbers work."""
        if not 1 <= pdf_page <= self.filing(doc_id).document.pdf_pages:
            return None
        path = self.pages / doc_id / f"{pdf_page}.png"
        return path if path.is_file() else None


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)


def _add_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    def api_error(_: Request, error: ApiError) -> JSONResponse:
        return _error(error.status, error.code, error.message)

    @app.exception_handler(RequestValidationError)
    def bad_request(_: Request, error: RequestValidationError) -> JSONResponse:
        problems = [(p["type"], str(p["loc"][-1])) for p in error.errors()]
        if ("string_too_long", "question") in problems:
            return _error(422, "question_too_long", "A question may have at most 300 characters.")
        if ("string_too_short", "question") in problems:
            return _error(422, "question_empty", "Type a question first.")
        names = ", ".join(sorted({name for _, name in problems}))
        return _error(422, "invalid_request", f"The request is not complete or not valid: {names}.")

    @app.exception_handler(HTTPException)
    def http_error(_: Request, error: HTTPException) -> JSONResponse:
        code = _CODES.get(error.status_code, "http_error")
        messages = {404: "There is nothing at this address.", 405: "This address does not allow that."}
        return _error(error.status_code, code, messages.get(error.status_code, "The request failed."))

    @app.exception_handler(Exception)
    def crashed(_: Request, error: Exception) -> JSONResponse:
        log.error("The request failed", exc_info=error)
        return _error(500, "internal_error", "Something went wrong here. Try again.")


def create_app(
    *,
    client: ModelClient | None = None,
    database: Path = DATABASE,
    registry: Path = REGISTRY,
    pages: Path = PAGES,
    runs: RunStore | None = None,
    saved_answers: Path = SAVED_ANSWERS,
    web: Path = WEB,
    eval_result: Path = EVAL_RESULT,
    limiter: Limiter | None = None,
) -> FastAPI:
    """Build the app. Tests pass their own files and a saved model reply."""
    app = FastAPI(title="CellProof", version=VERSION)
    library = Library(database, registry, pages)
    model, store = client or default_client(), runs or RunStore()
    saved, limit = load_saved(saved_answers), limiter or Limiter()
    _add_error_handlers(app)

    @app.api_route("/api/health", methods=["GET", "HEAD"])
    def health() -> HealthResponse:
        """Say that the server is up. This does not contact the model."""
        first = SERVICES[model_order()[0]][0]().model
        return HealthResponse(status="ok", version=VERSION, model=first)

    @app.get("/api/documents")
    def documents() -> list[DocumentView]:
        """List the filings that can be asked about."""
        found = []
        for doc_id in library.ids:
            filing = library.filing(doc_id)
            numbers = range(1, filing.document.pdf_pages + 1)
            found.append(DocumentView(
                **filing.document.model_dump(), years=filing.years,
                pages=[n for n in numbers if library.page_image(doc_id, n)],
                examples=library.examples.get(doc_id, []),
            ))  # fmt: skip
        return found

    @app.post(
        "/api/ask",
        responses={code: {"model": ErrorResponse} for code in (404, 422, 429, 503)},
    )
    def ask(body: AskRequest, request: Request) -> Answer:
        """Answer one question. A refusal is a normal answer, with status 200."""
        if not limit.allow(visitor_of(request)):
            raise ApiError(429, "too_many_questions",
                           "You can ask 10 questions a minute. Wait a moment, then try again.")  # fmt: skip
        filing = library.filing(body.doc_id)
        try:
            return answer_question(body.question, filing, model, saved, store)
        except ModelServiceError as error:
            log.warning("No model answered: %s", error)
            raise ApiError(
                503, "model_unavailable",
                "The model service is not available now, so there is no answer. Try again in a minute.",
            ) from None  # fmt: skip

    @app.get("/api/runs/{run_id}")
    def run(run_id: str) -> RunView:
        """Return one saved run."""
        if (found := store.find(run_id)) is None:
            raise ApiError(404, "unknown_run", "There is no saved run with this id.")
        return RunView(**found)

    @app.get("/api/cells/{cell_id}")
    def cell(cell_id: str) -> CellDetail:
        """Return one cell, with its place on the page and its second read."""
        ref = parse_cell_id(cell_id)
        filing = library.filing(ref.doc) if ref and ref.doc in library.ids else None
        found = next((c for c in filing.cells if c.id == cell_id), None) if filing else None
        if filing is None or found is None:
            raise ApiError(404, "unknown_cell", "There is no cell with this id.")
        table = filing.tables[found.table_id]
        value = None if found.value is None else f"{found.value:f}"
        same = ("raw_text", "unit", "period", "bbox", "manual_fix", "section", "currency", "metric",
                "value_ok", "row_ok", "col_ok")  # fmt: skip
        return CellDetail(
            cell_id=found.id, doc_id=filing.document.id, label=cell_label(found), value=value,
            pdf_page=table.pdf_page, printed_page=table.printed_page, table_title=table.title,
            column=found.col_path, **{name: getattr(found, name) for name in same},
        )  # fmt: skip

    @app.get("/api/pages/{doc_id}/{pdf_page}.png")
    def page(doc_id: str, pdf_page: int) -> FileResponse:
        """Return the image of one PDF page."""
        path = library.page_image(doc_id, pdf_page)
        if path is None:
            raise ApiError(404, "unknown_page", "There is no image of this page.")
        return FileResponse(path, media_type="image/png", headers={"Cache-Control": "public, max-age=3600"})

    @app.get("/api/eval")
    def evaluation() -> dict[str, Any]:
        """Return the final test results, or say that nothing was measured yet."""
        try:
            result = json.loads(eval_result.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"measured": False}
        return result if isinstance(result, dict) and result.get("measured") else {"measured": False}

    if web.is_dir():
        app.mount("/", StaticFiles(directory=web, html=True), name="web")
    else:
        @app.api_route("/", methods=["GET", "HEAD"], response_class=HTMLResponse)
        def home() -> str:
            """Show the home page until the interface is built."""
            return HOME_PAGE

    return app


app = create_app()
