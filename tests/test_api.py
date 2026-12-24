"""Every endpoint, with a saved reply in place of the model."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.limits import Limiter
from api.main import create_app
from engine.filing import REGISTRY
from engine.intent import read_intent
from engine.model_client import BackupClient, ModelServiceError
from engine.rule_program import write_program
from engine.runs import RunStore
from tests.saved_client import D1, D2, D4, SAVED, T1, T2, SavedClient

CELL = "infy26c:p3:t1:r20:c3"


@pytest.fixture
def site(tmp_path: Path):
    """Return a function that starts the website with chosen replies and files."""

    def start(*replies, client=None, **options) -> TestClient:
        options.setdefault("runs", RunStore(tmp_path / "runs.db"))
        options.setdefault("saved_answers", tmp_path / "saved.json")
        options.setdefault("web", tmp_path / "no-web")
        app = create_app(client=client or SavedClient(*replies), **options)
        return TestClient(app)

    return start


def ask(site: TestClient, question: str, doc_id: str = "infy26c", **options):
    return site.post("/api/ask", json={"doc_id": doc_id, "question": question}, **options)


def error_of(response) -> str:
    body = response.json()
    assert set(body) == {"error"}
    assert set(body["error"]) == {"code", "message"}
    return body["error"]["code"]


def test_the_main_demo_end_to_end(site) -> None:
    web = site(SAVED["main_demo"])
    response = ask(web, D1)
    assert response.status_code == 200
    answer = response.json()
    figures = {r["name"]: r["display"] for r in answer["results"]}
    assert (figures["answer"], figures["reported"]) == ("9.77%", "6.35%")
    assert (figures["charge"], figures["gratuity_share"]) == ("\u20b91,289 crore", "93.8%")
    cited = [*answer["operands"], *answer["notes"]]
    assert {place["pdf_page"] for place in cited} == {3, 41, 45}
    assert "non-recurring" in answer["notes"][0]["text"]
    assert answer["reconciles_with"]["raw_text"] == "41,284"
    assert (answer["model"], answer["saved_answer"]) == ("saved-replies", False)
    for place in cited:
        assert web.get(f"/api/pages/infy26c/{place['pdf_page']}.png").status_code == 200


def test_the_answer_has_every_agreed_field(site) -> None:
    answer = ask(site(SAVED["main_demo"]), D1).json()
    assert set(answer) == {
        "run_id", "status", "headline", "results", "program", "operands", "notes",
        "reconciles_with", "gates", "warnings", "choices", "refusal", "saved_answer", "latency_ms",
        "model", "prompt_version", "year_note", "saved_at",
    }  # fmt: skip
    assert set(answer["operands"][0]) == {
        "cell_id", "label", "raw_text", "unit", "period", "pdf_page", "printed_page", "bbox",
        "manual_fix",
    }  # fmt: skip


def test_a_refusal_is_status_200(site) -> None:
    response = ask(site(), D4)
    assert (response.status_code, response.json()["status"]) == (200, "refused")


def test_each_choice_can_be_sent_back(site, filing) -> None:
    choices = ask(site(), "How much did profit grow in FY2026?").json()["choices"]
    assert choices
    for choice in choices:
        reply = write_program(read_intent(choice["question"], filing), filing)
        answer = ask(site(reply), choice["question"]).json()
        assert answer["results"][0]["display"] == choice["display"]


def test_the_eleventh_question_in_a_minute_is_limited(site) -> None:
    now = [0.0]
    web = site(limiter=Limiter(clock=lambda: now[0]))
    assert [ask(web, D4).status_code for _ in range(10)] == [200] * 10
    response = ask(web, D4)
    assert (response.status_code, error_of(response)) == (429, "too_many_questions")
    now[0] = 60.0
    assert ask(web, D4).status_code == 200


def test_visitors_are_told_apart_only_behind_render(site, monkeypatch) -> None:
    monkeypatch.delenv("RENDER", raising=False)
    web = site(limiter=Limiter(questions=1))
    one, two = ({"X-Forwarded-For": f"203.0.113.{n}, 10.0.0.1"} for n in (1, 2))
    assert [ask(web, D4, headers=h).status_code for h in (one, two)] == [200, 429]
    monkeypatch.setenv("RENDER", "true")
    assert [ask(web, D4, headers=h).status_code for h in (one, two, one)] == [200, 200, 429]


@pytest.mark.parametrize(
    ("body", "status", "code"),
    [
        ({"doc_id": "infy26c", "question": "x" * 301}, 422, "question_too_long"),
        ({"doc_id": "infy26c", "question": ""}, 422, "question_empty"),
        ({"question": "What was revenue?"}, 422, "invalid_request"),
        ({"doc_id": "../x", "question": "What was revenue?"}, 404, "unknown_document"),
    ],
)
def test_bad_requests(site, body, status: int, code: str) -> None:
    response = site().post("/api/ask", json=body)
    assert (response.status_code, error_of(response)) == (status, code)


def failing() -> BackupClient:
    return BackupClient(
        SavedClient(ModelServiceError("Busy.")), SavedClient(ModelServiceError("Busy too."))
    )


def test_when_the_first_service_fails_the_second_is_used(site) -> None:
    second = SavedClient(SAVED["main_demo"])
    second.model = "second-model"
    client = BackupClient(SavedClient(ModelServiceError("Busy.")), second)
    answer = ask(site(client=client), D1).json()
    assert (answer["status"], answer["model"]) == ("verified", "second-model")


def test_when_both_fail_the_stored_answer_is_served_and_labelled(site, tmp_path) -> None:
    good = ask(site(SAVED["main_demo"]), D1).json()
    entry = {"doc_id": "infy26c", "question": D1, "saved_at": "2026-12-23T10:00:00+00:00", "answer": good}
    path = tmp_path / "saved.json"
    path.write_text(json.dumps([entry]), encoding="utf-8")
    web = site(client=failing(), saved_answers=path)
    answer = ask(web, D1).json()
    assert (answer["saved_answer"], answer["saved_at"]) == (True, entry["saved_at"])
    assert answer["results"] == good["results"]
    assert web.get(f"/api/runs/{answer['run_id']}").json()["saved_from_cache"] is True


def test_when_both_fail_other_questions_get_a_plain_error(site) -> None:
    response = ask(site(client=failing()), "What was revenue in FY2026?")
    assert (response.status_code, error_of(response)) == (503, "model_unavailable")


def test_runs(site) -> None:
    web = site(SAVED["main_demo"])
    run_id = ask(web, D1).json()["run_id"]
    run = web.get(f"/api/runs/{run_id}").json()
    assert (run["id"], run["question"], run["saved_from_cache"]) == (run_id, D1, False)
    assert error_of(web.get("/api/runs/none")) == "unknown_run"


def test_documents(site) -> None:
    documents = site().get("/api/documents").json()
    document = documents[0]  # The interface chooses the first one.
    assert (document["id"], document["basis"]) == ("infy26c", "consolidated")
    assert (document["years"], document["pages"]) == (["FY2025", "FY2026"], [2, 3, 6, 41, 45])


def test_each_filing_has_its_own_examples(site) -> None:
    documents = {d["id"]: d["examples"] for d in site().get("/api/documents").json()}
    assert {doc: [(e["label"], e["question"]) for e in found] for doc, found in documents.items()} == {
        "infy26c": [
            ("Profit growth without one-offs", D1),
            ("Free cash flow share of revenue", D2),
            ("A question it refuses", D4),
        ],
        "tcs26c": [
            ("Profit growth without one-offs", T1),
            ("A question with two meanings", T2),
            ("A question it refuses", "What was TCS's standalone revenue in FY2026?"),
        ],
    }


def test_a_filing_without_examples_has_an_empty_list(site, tmp_path) -> None:
    entries = json.loads(REGISTRY.read_text(encoding="utf-8"))
    for entry in entries:
        del entry["examples"]
    registry = tmp_path / "registry.json"
    registry.write_text(json.dumps(entries), encoding="utf-8")
    documents = site(registry=registry).get("/api/documents").json()
    assert [d["examples"] for d in documents] == [[], []]


def test_a_page_with_an_image_but_no_table_is_listed(site) -> None:
    documents = {d["id"]: d for d in site().get("/api/documents").json()}
    assert documents["tcs26c"]["pages"] == [1, 2, 6, 61, 62]


def test_cells(site) -> None:
    cell = site().get(f"/api/cells/{CELL}").json()
    assert (cell["raw_text"], cell["value"], cell["pdf_page"]) == ("39,995", "39995", 3)
    for wrong in ("infy26c:p3:t1:r999:c3", "other:p3:t1:r20:c3", "nonsense"):
        assert error_of(site().get(f"/api/cells/{wrong}")) == "unknown_cell"


@pytest.mark.parametrize(
    "path",
    ["infy26c/4.png", "infy26c/999.png", "infy26c/0.png", "infy26c/-3.png", "infy26c/x.png",
     "other/3.png", "..%2Finfy26c/3.png", "infy26c/..%2F..%2Fcellproof.db", "%2e%2e/3.png"],
)  # fmt: skip
def test_only_known_pages_are_served(site, path: str) -> None:
    web = site()
    assert web.get("/api/pages/infy26c/3.png").headers["content-type"] == "image/png"
    response = web.get(f"/api/pages/{path}")
    assert response.status_code in (404, 422)
    error_of(response)


def test_evaluation(site, tmp_path) -> None:
    path = tmp_path / "final.json"
    assert site(eval_result=path).get("/api/eval").json() == {"measured": False}
    path.write_text("not finished", encoding="utf-8")
    assert site(eval_result=path).get("/api/eval").json() == {"measured": False}
    path.write_text('{"measured": true, "commit": "abc"}', encoding="utf-8")
    assert site(eval_result=path).get("/api/eval").json()["commit"] == "abc"


@pytest.mark.parametrize("path", ["/", "/api/health"])
def test_uptime_checks_may_use_head(site, path: str) -> None:
    response = site().head(path)
    assert (response.status_code, response.content) == (200, b"")


def test_the_built_interface_is_served_when_it_exists(site, tmp_path) -> None:
    folder = tmp_path / "dist"
    folder.mkdir()
    (folder / "index.html").write_text("<p>The interface</p>", encoding="utf-8")
    web = site(web=folder)
    assert "The interface" in web.get("/").text
    assert web.head("/").status_code == 200
    assert web.get("/api/health").json()["status"] == "ok"
    assert error_of(web.get("/api/nothing")) == "not_found"


def test_unknown_addresses_use_the_same_error_shape(site) -> None:
    assert error_of(site().get("/api/nothing")) == "not_found"
    assert error_of(site().get("/api/ask")) == "method_not_allowed"


def test_the_app_starts_and_refuses_without_any_key(site, monkeypatch) -> None:
    for name in ("GEMINI_API_KEY", "GROQ_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    from engine.model_client import default_client

    web = site(client=default_client())
    assert web.get("/api/health").status_code == 200
    assert ask(web, D4).json()["status"] == "refused"
    assert error_of(ask(web, "What was revenue in FY2026?")) == "model_unavailable"


def test_health_names_the_model_that_is_asked_first(site, monkeypatch) -> None:
    monkeypatch.setenv("MODEL_ORDER", "groq,gemini")
    assert site().get("/api/health").json()["model"] == "openai/gpt-oss-120b"
