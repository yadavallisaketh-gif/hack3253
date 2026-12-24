"""The runner, with invented questions and saved replies. No test contacts a model."""

import json

import pytest

from engine.model_client import ModelServiceError
from eval import run_eval
from eval.report import SavedRun, evaluate, for_website, lines_for, stopped_early_note
from eval.run_eval import ask_all, planted_faults, replay_differences, start_or_continue
from eval.schema import as_line
from eval.systems import PatientClient, StopRun, run_cellproof
from tests.eval_data import (
    FILINGS,
    GROWTH_PROGRAM,
    NON_RECURRING,
    REPORTED_PROGRAM,
    REVENUE_PROGRAM,
    a_reply,
    growth,
    question,
    refusal,
)
from tests.saved_client import SavedClient

QUESTIONS = [question(), growth(), refusal()]
BUSY = ModelServiceError("Groq says the free limit is used up (error 429). Wait a minute.")
REPLIES = [
    REVENUE_PROGRAM, a_reply(value="5000", unit="INR crore"),
    REPORTED_PROGRAM, GROWTH_PROGRAM, a_reply(value="-12.5", unit="percent"),
    a_reply("NOT_IN_FILING"),
]  # fmt: skip


class Clock:
    def __init__(self) -> None:
        self.now, self.slept = 0.0, []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


def patient(*replies) -> PatientClient:
    clock = Clock()
    return PatientClient(SavedClient(*replies), sleep=clock.sleep, clock=clock)


def new_run(path) -> SavedRun:
    return start_or_continue(path, "dev", "groq", "saved-replies", "abc1234")


@pytest.fixture
def finished(tmp_path) -> SavedRun:
    path = tmp_path / "dev_saved.json"
    ask_all(QUESTIONS, FILINGS, patient(*REPLIES), new_run(path), path, say=lambda _: None)
    return run_eval.load_run(path)


def test_all_systems_are_scored(finished) -> None:
    details = evaluate(QUESTIONS, finished, FILINGS, planted_faults(FILINGS))

    def shown(system: str, metric: str) -> str:
        return str(details.systems[system][0].metrics[metric])

    assert shown("cellproof", "verified_answer_accuracy") == "3 of 3"
    assert shown("baseline_a", "verified_answer_accuracy") == "2 of 3"
    assert shown("baseline_a", "wrong_answers_shown") == "1 of 3"
    # The first program ignored the one-off items. Without the gates that answer is shown.
    assert shown("baseline_b", "verified_answer_accuracy") == "2 of 3"
    assert shown("baseline_b", "wrong_answers_shown") == "1 of 3"
    assert str(details.ablation["all gates on"]["wrong_answers_shown"]) == "0 of 3"
    assert str(details.ablation["all gates on"]["wrong_refusals"]) == "1 of 2"
    assert "3 questions" in "\n".join(lines_for(finished, details))


def test_the_website_file_has_the_agreed_shape(finished) -> None:
    details = evaluate(QUESTIONS, finished, FILINGS, planted_faults(FILINGS))
    website = for_website(finished, details, ("all", "dev"))
    assert set(website) == {
        "measured", "run_at", "commit", "model", "note", "systems", "failures", "faults"
    }  # fmt: skip
    assert [s["name"] for s in website["systems"]] == ["cellproof", "baseline_a", "baseline_b"]
    assert [one["set"] for one in website["systems"][0]["sets"]] == ["all", "dev"]
    count = website["systems"][0]["sets"][0]["metrics"]["citation_recall"]
    assert count == {"numerator": 6, "denominator": 6}
    json.dumps(website)


def test_a_stopped_run_continues_without_asking_again(tmp_path) -> None:
    path = tmp_path / "dev_saved.json"
    first = patient(REPLIES[0], *[BUSY] * 8)
    with pytest.raises(StopRun, match="later"):
        ask_all(QUESTIONS, FILINGS, first, new_run(path), path, say=lambda _: None)
    saved = run_eval.load_run(path)
    assert (len(saved.records), saved.records[0].baseline_a) == (1, None)
    second = patient(*REPLIES[1:])
    ask_all(QUESTIONS, FILINGS, second, new_run(path), path, say=lambda _: None)
    assert second.inner.replies == []
    third = patient()
    ask_all(QUESTIONS, FILINGS, third, new_run(path), path, say=lambda _: None)
    assert third.inner.prompts == []


def test_a_run_never_changes_its_model(finished, tmp_path) -> None:
    with pytest.raises(StopRun, match="one model"):
        start_or_continue(tmp_path / "dev_saved.json", "dev", "gemini", "other", "abc1234")


def test_calls_are_spaced_and_a_busy_service_is_tried_again() -> None:
    client = patient(BUSY, "one", "two")
    assert client.complete("", "").text == "one"
    assert client.complete("", "").text == "two"
    assert client.sleep.__self__.slept == [70, 70]
    assert [reply.text for reply in client.replies] == ["one", "two"]


def test_a_refused_key_stops_the_run_at_once() -> None:
    client = patient(ModelServiceError("Groq did not accept the API key (error 401)."), "one")
    with pytest.raises(StopRun, match="API key"):
        client.complete("", "")
    assert client.inner.replies == ["one"]


def test_a_question_stopped_by_the_rules_has_no_program(tmp_path) -> None:
    path, asks = tmp_path / "dev_saved.json", refusal(question=NON_RECURRING, expected_status="needs_choice")
    ask_all([asks], FILINGS, patient(a_reply("ASK")), new_run(path), path, say=lambda _: None)
    (record,) = run_eval.load_run(path).records
    assert (record.cellproof.status, record.replies) == ("needs_choice", [])
    assert (record.baseline_b.status, record.baseline_b.no_program) == ("refused", True)


def test_the_note_counts_every_question_where_no_model_was_asked(finished) -> None:
    assert "on 1 of 3 questions (3)" in stopped_early_note(finished)
    assert stopped_early_note(finished.model_copy(update={"records": finished.records[:2]})) is None
    first, second, third = (record.model_copy(deep=True) for record in finished.records)
    for number, (record, status) in enumerate(
        [(first, "refused"), (second, "needs_choice"), (third, "refused")], start=1
    ):
        record.id, record.replies, record.baseline_b.status = f"locked-L{number}", [], status
    third.baseline_b.no_program = True
    note = stopped_early_note(finished.model_copy(update={"records": [first, second, third]}))
    assert "on 3 of 3 questions (L1, L2, L3)" in note
    assert "Baseline B refused L1 too" in note
    assert "asked for a choice on L2" in note
    assert "On L3 CellProof was stopped by a check that is off" in note


def test_stored_answers_are_never_used(filing) -> None:
    from tests.saved_client import D2

    down = ModelServiceError("Groq sent no complete reply (reason: length).")
    outcome, _ = run_cellproof(D2, filing, patient(down, down, down))
    assert outcome.status == "service_error"


def test_replaying_gives_the_same_outcomes(finished) -> None:
    assert replay_differences(finished, FILINGS) == []


def test_rebuild_needs_no_model_and_finds_a_changed_figure(finished, tmp_path, monkeypatch, capsys) -> None:
    lines = "".join(f"{as_line(q)}\n" for q in QUESTIONS)
    (tmp_path / "dev.jsonl").write_text(lines, encoding="utf-8")
    monkeypatch.setattr(run_eval, "load_filings", lambda questions: FILINGS)
    _, website = run_eval.results_of(finished, QUESTIONS, FILINGS)
    run_eval.write_json(tmp_path / "dev.json", website)
    assert run_eval.rebuild("dev", tmp_path, tmp_path) == 0
    assert "are the same as dev.json" in capsys.readouterr().out
    # Only another note: the note is updated.
    run_eval.write_json(tmp_path / "dev.json", {**website, "note": "Old words."})
    assert run_eval.rebuild("dev", tmp_path, tmp_path) == 0
    assert json.loads((tmp_path / "dev.json").read_text(encoding="utf-8")) == website
    # Another figure: nothing is written, not even the note.
    website["systems"][0]["sets"][0]["metrics"]["numerical_accuracy"]["numerator"] += 1
    website["note"] = "Old words."
    run_eval.write_json(tmp_path / "dev.json", website)
    assert run_eval.rebuild("dev", tmp_path, tmp_path) == 1
    assert json.loads((tmp_path / "dev.json").read_text(encoding="utf-8")) == website


# The final test ---------------------------------------------------------------------------------


def test_a_final_file_is_never_replaced(tmp_path) -> None:
    (tmp_path / "final.json").write_text("{}", encoding="utf-8")
    with pytest.raises(StopRun, match="runs once"):
        run_eval.check_final(tmp_path)


@pytest.mark.parametrize(
    ("problems", "changed", "message"),
    [(["Hash is wrong."], "", "Hash is wrong"), ([], " M engine/answer.py", "not committed"), ([], "", "")],
)  # fmt: skip
def test_the_final_test_needs_good_questions_and_clean_code(
    tmp_path, monkeypatch, problems: list[str], changed: str, message: str
) -> None:
    (tmp_path / "hashes.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(run_eval, "EVAL", tmp_path)
    monkeypatch.setattr(run_eval, "check", lambda: (problems, []))
    monkeypatch.setattr(run_eval, "git", lambda *arguments: changed)
    if message:
        with pytest.raises(StopRun, match=message):
            run_eval.check_final(tmp_path)
    else:
        run_eval.check_final(tmp_path)


def test_a_filing_that_is_missing_stops_the_run() -> None:
    with pytest.raises(StopRun, match="nowhere26c is not in the database"):
        run_eval.load_filings([question(doc_id="nowhere26c")])


def test_a_cell_that_is_missing_stops_the_run() -> None:
    from tests.eval_data import name

    with pytest.raises(StopRun, match="was not found"):
        run_eval.check_questions([question(required_cells=[name("no such row")])], FILINGS)


def test_changed_code_cannot_finish_a_final_test(monkeypatch) -> None:
    monkeypatch.setattr(run_eval, "git", lambda *arguments: "engine/answer.py")
    with pytest.raises(StopRun, match="code changed"):
        run_eval.same_code("abc1234")


def test_the_result_is_served_by_the_website(finished, tmp_path) -> None:
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from api.main import create_app

    details = evaluate(QUESTIONS, finished, FILINGS, planted_faults(FILINGS))
    path = tmp_path / "final.json"
    run_eval.write_json(path, for_website(finished, details, ("all", "dev")))
    app = create_app(client=SavedClient(), eval_result=path)
    assert TestClient(app).get("/api/eval").json()["measured"] is True
