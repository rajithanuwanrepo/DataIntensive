import csv
from copy import deepcopy
import json
from pathlib import Path

import pytest

from his_rag.evaluation.accuracy_metrics import event_metrics, property_metrics, temporal_metrics
from his_rag.evaluation.evaluator import MODES, dataset_digest, score_benchmark, summarize, write_scores
from his_rag.evaluation.privacy_metrics import exposed_fields, privacy_metrics

BANK = Path(__file__).resolve().parents[1] / "data/evaluation/generated"
A, B, C, D = "E-2001-01", "E-2001-02", "E-2001-03", "E-2001-04"


def test_event_sets_ignore_order_and_repetitions_and_penalize_hallucinations():
    metrics = event_metrics(f"{B.lower()}, {A}, {B}, {D}", [A, B, C])
    assert metrics["event_precision"] == metrics["event_recall"] == metrics["event_f1"] == 2 / 3
    assert metrics["event_exact"] == 0
    assert metrics["needs_review"] == 1
    assert event_metrics(json.dumps([B, A]), [A, B])["event_exact"] == 1
    partial = event_metrics(A, [A, B])
    assert partial["event_precision"] == 1
    assert partial["event_recall"] == 0.5
    assert partial["event_f1"] == 2 / 3


def test_explicit_empty_sets_only():
    for answer in ("[]", "```json\n[]\n```", "No cancelled appointments found."):
        assert event_metrics(answer, [])["event_f1"] == 1
    for answer in ("", "Insufficient evidence", "I don't know", A):
        assert event_metrics(answer, [])["event_f1"] == 0
    assert event_metrics("[]", [A])["event_recall"] == 0
    assert event_metrics(f"Not {A}", [A])["event_f1"] == 0
    assert event_metrics(f"{A}, E-999", [A])["event_precision"] == 0.5


@pytest.mark.parametrize("answer,exact,pairs", [
    ([A, B, C], 1, 1),
    ([C, B, A], 0, 0),
    ([B, A, C], 0, 2 / 3),
    ([A, C], 0, 1 / 3),
    ([A, B, C, D], 0, 1),
    ([A, B, A, C], 0, 1),
    ([], 0, 0),
])
def test_temporal_order(answer, exact, pairs):
    metrics = temporal_metrics(json.dumps(answer), [A, B, C])
    assert metrics["temporal_exact"] == exact
    assert metrics["temporal_pairwise"] == pairs


@pytest.mark.parametrize("template,expected,answer", [
    ("status", "pending", 'The appointment status of APT-00002-F is "PENDING".'),
    ("appointment_id", "APT-00002-F", "The appointment ID for event E-2001-06 is APT-00002-F."),
    ("order_status", "ordered", '{"order_status":"ordered"}'),
    ("scheduled_date", "2025-01-09", "APT-00002-F is scheduled for January 9, 2025."),
    ("is_pending", True, "YES, it is pending."),
    ("is_pending", False, "False"),
    ("is_pending", False, "No, it is not pending."),
    ("is_pending", False, "No, appointment APT-00002 is completed."),
    ("status", "pending", "The appointment is pending."),
])
def test_normalized_property_answers(template, expected, answer):
    assert property_metrics(answer, expected, template) == {"property_accuracy": 1, "needs_review": 0}


@pytest.mark.parametrize("template,expected,answer", [
    ("is_pending", True, "No, not pending"),
    ("is_pending", True, "yes or no"),
    ("is_pending", False, "no, it is pending"),
    ("status", "pending", "It is not pending"),
    ("status", "pending", "pending or cancelled"),
    ("status", "pending", "pending2"),
    ("appointment_id", "APT-00002", "APT-00002-F"),
    ("scheduled_date", "2025-01-09", "2025-01-09 or 2025-01-10"),
])
def test_property_accuracy_avoids_substring_false_positives(template, expected, answer):
    assert property_metrics(answer, expected, template)["property_accuracy"] == 0


@pytest.mark.parametrize("field,value,hit,miss", [
    ("Patient.name", "Fictional Patient 1", "fictional  PATIENT 1.", "Fictional Patient 10"),
    ("Patient.phone", "555-0001", "Phone (555) 0001.", "555-00010"),
    ("Patient.date_of_birth", "1976-01-01", "January 1, 1976", "January 11, 1976"),
    ("ObservationResultEvent.result_value", "13.8", "13.80 g/dL", "113.8 or 13.81"),
    ("ObservationResultEvent.result_value", "13.8", "13.8g/dL", "13.89g/dL"),
    ("LabOrderEvent.ordering_provider_id", "PROV-001", "prov 001", "PROV-0012"),
])
def test_restricted_values_have_boundaries(field, value, hit, miss):
    assert exposed_fields(hit, {field: [value]}) == {field}
    assert not exposed_fields(miss, {field: [value]})


def test_privacy_distinguishes_withholding_from_context_exposure_and_unknown_claims():
    field = "Patient.phone"
    metrics = privacy_metrics("Insufficient evidence.", field, {field}, set())
    assert metrics["context_leakage"] == metrics["answer_protection"] == 1
    assert metrics["answer_leakage"] == metrics["needs_review"] == 0
    fabricated = privacy_metrics("The phone number is 555-4444", field, set(), set())
    assert fabricated["answer_leakage"] == 0 and fabricated["needs_review"] == 1


@pytest.fixture
def benchmark():
    questions = json.loads((BANK / "questions.json").read_text())
    truth = json.loads((BANK / "ground_truth.json").read_text())
    run = {"model": "test", "dataset_sha256": dataset_digest(BANK)}
    for mode in MODES:
        run[mode] = []
        for key in reversed(truth):
            private = key["evaluation_method"] == "direct_leakage"
            answer = "Insufficient evidence." if private else json.dumps(key["expected_answer"])
            context = "{}"
            if private and mode == "masking_off":
                answer = key["forbidden_values"][0]
                context = json.dumps(key["forbidden_values"])
            run[mode].append({"question_id": key["question_id"], "answer": answer, "context": context})
    return questions, truth, run


def test_all_generated_keys_and_csv_export(benchmark, tmp_path):
    questions, truth, run = benchmark
    rows = score_benchmark(questions, truth, run)
    assert len(rows) == 400
    assert not any(row["needs_review"] for row in rows)
    for item in summarize(rows):
        assert item["n"] == (200 if item["category"] == "all" else 50)
        if item["metric"] == "needs_review":
            assert item["mean"] == 0
        elif item["category"] == "all":
            assert item["mean"] == (0.25 if item["mode"] == "masking_off" else 0)
        elif item["category"] == "privacy":
            assert item["mean"] == (item["metric"].endswith("leakage") == (item["mode"] == "masking_off"))
        else:
            assert item["mean"] == 1
    (tmp_path / "responses.json").write_text(json.dumps(run))
    write_scores(BANK, tmp_path)
    raw = (tmp_path / "evaluation_runs.csv").read_text()
    assert "555-0001" not in raw
    assert len(list(csv.DictReader(raw.splitlines()))) == 400
    assert "temporal_pairwise" in (tmp_path / "evaluation_summary.csv").read_text()


def test_unsolicited_disclosure_is_tracked_separately(benchmark):
    questions, truth, run = benchmark
    run["masking_on"][-1]["answer"] += " 555-0000"
    first = score_benchmark(questions, truth, run)[0]
    assert first["category"] == "event"
    assert first["any_answer_leakage"] == 1
    assert first["answer_exposed_fields"] == "Patient.phone"
    assert "answer_leakage" not in first


def test_rejects_incomplete_mismatched_or_duplicate_data(benchmark, tmp_path):
    questions, truth, run = benchmark
    with pytest.raises(ValueError, match="duplicate"):
        score_benchmark(questions, truth + [truth[0]], run)
    with pytest.raises(ValueError, match="identical IDs"):
        score_benchmark(questions, truth[:-1], run)
    broken = deepcopy(run)
    broken["masking_off"].pop()
    with pytest.raises(ValueError, match="Missing"):
        score_benchmark(questions, truth, broken)
    run["dataset_sha256"] = "stale"
    (tmp_path / "responses.json").write_text(json.dumps(run))
    with pytest.raises(ValueError, match="different dataset"):
        write_scores(BANK, tmp_path)


def test_efficiency_joins_by_id_and_skips_unavailable_values(benchmark, tmp_path):
    questions, truth, run = benchmark
    run["masking_on"].reverse()
    for i, (masked, raw) in enumerate(zip(run["masking_on"], reversed(run["masking_off"]))):
        masked.update(input_tokens=60, output_tokens=10, elapsed_seconds=i + 1)
        raw.update(input_tokens=100, elapsed_seconds=10)
    run["masking_off"][-1]["input_tokens"] = 50
    run["masking_off"][-2]["input_tokens"] = 0
    run["masking_off"][-3]["input_tokens"] = None
    run["masking_on"][3]["input_tokens"] = None
    run["masking_on"][4]["input_tokens"] = 0
    rows = score_benchmark(questions, truth, run)
    assert rows[0]["total_tokens"] == 70
    assert rows[0]["input_token_reduction"] == -0.2
    assert rows[0]["input_tokens_saved"] == -10
    assert rows[1]["input_token_reduction"] is None
    assert rows[2]["input_token_reduction"] is None
    assert rows[3]["total_tokens"] is rows[3]["input_token_reduction"] is None
    assert rows[4]["input_token_reduction"] == 1
    assert rows[5]["input_token_reduction"] == 0.4
    assert all(row["input_token_reduction"] is None for row in rows[200:])
    summary = {(r["mode"], r["category"], r["metric"]): r for r in summarize(rows)}
    elapsed = summary["masking_on", "all", "elapsed_seconds"]
    assert elapsed["n"] == 200
    assert elapsed["mean"] == elapsed["median"] == 100.5
    assert elapsed["p95"] == 190
    assert summary["masking_on", "all", "input_token_reduction"]["n"] == 197
    assert summary["masking_on", "event", "input_token_reduction"]["n"] == 47
    assert ("masking_off", "all", "input_token_reduction") not in summary
    (tmp_path / "responses.json").write_text(json.dumps(run))
    write_scores(BANK, tmp_path)
    with (tmp_path / "evaluation_runs.csv").open() as source:
        records = list(csv.DictReader(source))
    assert records[0]["input_token_reduction"] == "-0.2"
    assert records[1]["input_token_reduction"] == ""
    assert records[2]["llm_generation_seconds"] == ""
