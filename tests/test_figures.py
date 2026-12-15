import csv
from pathlib import Path

import numpy as np
import pytest

from his_rag.evaluation.evaluator import summarize
from his_rag.evaluation.figures import Reports, Sample, _interval, generate_figures


@pytest.fixture
def rows():
    records = []
    for patient in range(2):
        for category in ("event", "property", "temporal", "privacy"):
            for mode in ("masking_off", "masking_on"):
                masked = int(mode == "masking_on")
                metrics = {
                    "event": dict(event_precision=1, event_recall=1, event_f1=1, event_exact=1),
                    "property": dict(property_accuracy=patient),
                    "temporal": dict(temporal_exact=0, temporal_pairwise=0.75),
                    "privacy": dict(context_protection=masked, answer_protection=masked),
                }[category]
                inputs = 100 if not masked else 60
                records.append(dict(
                    model="test", question_id=f"{patient}-{category}", patient_id=f"P-{patient}",
                    mode=mode, category=category, template="test",
                    input_tokens=inputs, output_tokens=10, total_tokens=inputs + 10,
                    elapsed_seconds=patient + 0.5, any_context_leakage=1 - masked,
                    any_answer_leakage=1 - masked, **metrics,
                ))
    return records


def write_reports(directory: Path, rows):
    for tag, data in (("runs", rows[::-1]), ("summary", summarize(rows))):
        with (directory / f"evaluation_{tag}.csv").open("w", newline="") as target:
            columns = list(dict.fromkeys(key for row in data for key in row))
            writer = csv.DictWriter(target, fieldnames=columns)
            writer.writeheader()
            writer.writerows(data)


def test_figures_export_all_formats_and_correct_denominators(tmp_path, rows):
    write_reports(tmp_path, rows)
    output = tmp_path / "export"
    paths = generate_figures(tmp_path, output)
    assert len(paths) == 12
    assert all(path.stat().st_size > 1000 for path in paths)
    assert {path.suffix for path in paths} == {".pdf", ".svg", ".png"}
    assert "40.0% mean input reduction (n = 8)" in (output / "03_tokens.svg").read_text()
    assert "Correctly ordered pairs" in (output / "01_accuracy.svg").read_text()
    report = Reports(tmp_path)
    assert len(report.sample("answer_protection", "privacy", rate=True).patients) == 2
    assert len(report.sample("any_answer_leakage", rate=True).patients) == 8


def test_missing_tokens_excluded_as_pairs_and_mock_is_marked(tmp_path, rows):
    rows[0]["input_tokens"] = None
    write_reports(tmp_path, rows)
    assert Reports(tmp_path).sample("input_tokens").values.shape == (7, 2)
    for row in rows:
        row.update(model="mock", input_tokens=None, output_tokens=None, total_tokens=None)
    write_reports(tmp_path, rows)
    paths = generate_figures(tmp_path)
    assert len(paths) == 9
    assert not any("03_tokens" in p.name for p in paths)
    assert "MOCK RUN" in (tmp_path / "figures/04_latency.svg").read_text()


def test_missing_pairs_and_stale_statistics_are_rejected(tmp_path, rows):
    write_reports(tmp_path, rows[:-1])
    with pytest.raises(ValueError, match="Missing masking mode"):
        Reports(tmp_path)
    write_reports(tmp_path, rows + [rows[0]])
    with pytest.raises(ValueError, match="duplicate"):
        Reports(tmp_path)
    write_reports(tmp_path, rows)
    path = tmp_path / "evaluation_runs.csv"
    path.write_text(path.read_text().replace(",100,", ",999,"))
    with pytest.raises(ValueError, match="disagree"):
        Reports(tmp_path).sample("input_tokens")


def test_intervals_resample_patients_as_units_and_preserve_modes():
    sample = Sample(["A"] * 10 + ["B"] * 10, np.array([[0, 1]] * 10 + [[1, 0]] * 10))
    low, high = _interval(sample)
    np.testing.assert_array_equal(low, [0, 0])
    np.testing.assert_array_equal(high, [1, 1])
    assert _interval(Sample(["A"], np.array([[1, 1]]))) is None
