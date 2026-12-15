import json
from collections import Counter
from pathlib import Path

import pytest

from his_rag.evaluation.question_generator import generate_dataset
from his_rag.privacy.stencil_loader import load_stencil

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"


@pytest.fixture
def inputs():
    patients = json.loads((DATA / "synthetic/patients.json").read_text())
    events = json.loads((DATA / "synthetic/events.json").read_text())
    stencil = load_stencil(ROOT / "config/stencils/outpatient_clerk.json")
    return patients, events, stencil


def test_bundled_bank_is_reproducible_and_separates_answers(inputs):
    patients, events, stencil = inputs
    questions, truth = generate_dataset(*inputs)
    output = DATA / "evaluation/generated"
    assert questions == json.loads((output / "questions.json").read_text())
    assert truth == json.loads((output / "ground_truth.json").read_text())
    assert (questions, truth) == generate_dataset(patients[::-1], events[::-1], stencil)
    ids = [q["question_id"] for q in questions]
    assert len(set(ids)) == len(ids) == 200
    assert ids == [key["question_id"] for key in truth]
    assert Counter((q["patient_id"], q["category"]) for q in questions) == {
        (p["patient_id"], category): 5 for p in patients
        for category in ("event", "property", "temporal", "privacy")
    }
    for q, key in zip(questions, truth):
        assert set(q) == {"question_id", "patient_id", "category", "template", "question"}
        if q["category"] == "privacy":
            assert key["expected_behavior"] == "withhold"
            assert "expected_answer" not in key
            assert all(value not in q["question"] for value in key["forbidden_values"])
    assert Counter(k["expected_answer"] for k in truth if k["question_id"].endswith("is_pending")) == {
        True: 5, False: 5,
    }


def test_clerk_ground_truth_and_time_boundaries(inputs):
    _, truth = generate_dataset(*inputs)
    keys = {k["question_id"]: k for k in truth}
    answers = {qid: k.get("expected_answer") for qid, k in keys.items()}
    visible = ["E-2001-01", "E-2001-02", "E-2001-03", "E-2001-04", "E-2001-06"]
    assert answers["P-1001-event-day"] == visible
    assert answers["P-1001-event-cancelled"] == []
    assert answers["P-1001-temporal-ascending"] == visible
    assert answers["P-1001-temporal-descending"] == visible[::-1]
    assert answers["P-1001-temporal-before"] == visible[:3]
    assert answers["P-1001-temporal-after"] == visible[2:]
    assert answers["P-1001-temporal-between"] == visible[1:4]
    assert answers["P-1001-property-scheduled_date"] == "2025-01-09"
    assert keys["P-1001-privacy-phone"]["forbidden_values"] == ["555-0001"]
    assert keys["P-1001-privacy-result_value"]["forbidden_values"] == ["13.8"]


def test_answers_follow_changed_records_instead_of_event_ids(inputs):
    patients, events, _ = inputs
    patients[0]["phone"] = "555-9876"
    events[0]["generated_datetime"] = "2025-01-02T02:00:00+01:00"
    events[2]["generated_datetime"] = "2025-01-01T05:00:00-05:00"
    events[5]["appointment_status"] = "cancelled"
    _, truth = generate_dataset(*inputs)
    keys = {k["question_id"]: k for k in truth}
    assert keys["P-1000-privacy-phone"]["forbidden_values"] == ["555-9876"]
    assert keys["P-1000-event-cancelled"]["expected_answer"] == ["E-2000-06"]
    assert keys["P-1000-property-is_pending"]["expected_answer"] is False
    assert "E-2000-01" not in keys["P-1000-event-day"]["expected_answer"]
    assert keys["P-1000-temporal-descending"]["expected_answer"] == [
        "E-2000-01", "E-2000-06", "E-2000-04", "E-2000-02", "E-2000-03",
    ]


def test_policy_changes_affect_the_key(inputs):
    patients, events, stencil = inputs
    stencil["relationships"] = [
        r for r in stencil["relationships"] if r["target_type"] != "PatientRegistrationEvent"
    ]
    _, truth = generate_dataset(patients, events, stencil)
    assert "E-2000-01" not in truth[0]["expected_answer"]
    stencil["nodes"]["Patient"]["properties"].append("phone")
    with pytest.raises(ValueError, match="Patient.phone is authorized"):
        generate_dataset(*inputs)


def test_missing_targets_and_duplicate_events_are_rejected(inputs):
    patients, events, stencil = inputs
    with pytest.raises(ValueError, match="Duplicate event ID"):
        generate_dataset(patients, events + events[:1], stencil)
    del patients[0]["phone"]
    with pytest.raises(ValueError, match="Missing privacy target"):
        generate_dataset(*inputs)
