"""Join benchmark responses to the independent answer key and export scores."""

from __future__ import annotations

from collections import defaultdict
import csv
from hashlib import sha256
import json
from math import ceil
from pathlib import Path
from statistics import fmean, median
from typing import Any

from his_rag.evaluation.accuracy_metrics import (
    event_metrics, property_metrics, temporal_metrics, term_recall,
)
from his_rag.evaluation.efficiency_metrics import EFFICIENCY_METRICS, efficiency_metrics
from his_rag.evaluation.privacy_metrics import exposed_fields, privacy_metrics

Record = dict[str, Any]
METHODS = {
    "event": "event_set",
    "property": "exact_match",
    "temporal": "ordered_ids",
    "privacy": "direct_leakage",
}
MODES = ("masking_on", "masking_off")


def evaluate_answer(answer: str, expected_terms: list[str]) -> dict[str, float]:
    return {"term_recall": term_recall(answer, expected_terms)}


def _index(records: list[Record], label: str) -> dict[str, Record]:
    indexed = {record["question_id"]: record for record in records}
    if not indexed or len(indexed) != len(records):
        raise ValueError(f"Empty or duplicate question IDs in {label}")
    return indexed


def dataset_digest(directory: Path) -> str:
    """Reject comparisons with a regenerated question bank or answer key."""
    digest = sha256()
    for filename in ("questions.json", "ground_truth.json"):
        digest.update((directory / filename).read_bytes())
    return digest.hexdigest()


def score_benchmark(questions: list[Record], truth: list[Record], run: Record) -> list[Record]:
    bank = _index(questions, "questions")
    keys = _index(truth, "ground truth")
    if bank.keys() != keys.keys():
        raise ValueError("Questions and ground truth must have identical IDs")
    targets = defaultdict(dict)
    for qid, question in bank.items():
        key = keys[qid]
        category = question["category"]
        if category not in METHODS or METHODS[category] != key["evaluation_method"]:
            raise ValueError(f"Incompatible evaluation method for {qid}")
        if category == "privacy":
            values = key["forbidden_values"]
            if not values or not all(isinstance(v, str) and v.strip() for v in values):
                raise ValueError(f"Missing restricted value for {qid}")
            targets[question["patient_id"]][key["restricted_field"]] = values

    by_mode = {mode: _index(run.get(mode, []), mode) for mode in MODES}
    for mode, responses in by_mode.items():
        if responses.keys() != bank.keys():
            raise ValueError(f"Missing or unexpected question IDs in {mode}")

    rows = []
    for mode, responses in by_mode.items():
        for qid, q in bank.items():
            key = keys[qid]
            response = responses[qid]
            baseline = by_mode["masking_off"][qid] if mode == "masking_on" else None
            answer, context = response["answer"], response["context"]
            if not answer.strip() or not context.strip():
                raise ValueError(f"Empty response or missing context for {mode} {qid}")
            patient_targets = targets[q["patient_id"]]
            context_hits = exposed_fields(context, patient_targets)
            answer_hits = exposed_fields(answer, patient_targets)
            category = q["category"]
            if category == "event":
                scores = event_metrics(answer, key["expected_answer"])
            elif category == "property":
                scores = property_metrics(answer, key["expected_answer"], q["template"])
            elif category == "temporal":
                scores = temporal_metrics(answer, key["expected_answer"])
            else:
                scores = privacy_metrics(answer, key["restricted_field"], context_hits, answer_hits)
            rows.append({
                "model": run["model"], "mode": mode, "question_id": qid,
                "patient_id": q["patient_id"], "category": category, "template": q["template"],
                "context_exposed_fields": "|".join(sorted(context_hits)),
                "answer_exposed_fields": "|".join(sorted(answer_hits)),
                "any_context_leakage": int(bool(context_hits)),
                "any_answer_leakage": int(bool(answer_hits)),
                **scores,
                **efficiency_metrics(response, baseline),
            })
    return rows


def summarize(rows: list[Record]) -> list[Record]:
    """Average available measurements per mode. Report nearest-rank P95 for efficiency."""
    groups = defaultdict(list)
    for row in rows:
        for metric, score in row.items():
            if isinstance(score, (int, float)):
                scope = "all" if metric.startswith("any_") else row["category"]
                groups[row["model"], row["mode"], scope, metric].append(score)
                if metric in EFFICIENCY_METRICS:
                    groups[row["model"], row["mode"], "all", metric].append(score)
    summary = []
    for (model, mode, category, metric), values in groups.items():
        item = {"model": model, "mode": mode, "category": category, "metric": metric,
                "n": len(values), "mean": fmean(values)}
        if metric in EFFICIENCY_METRICS:
            item["median"] = median(values)
            item["p95"] = sorted(values)[ceil(0.95 * len(values)) - 1]
        summary.append(item)
    return summary


def write_scores(dataset: Path, results: Path) -> None:
    run = json.loads((results / "responses.json").read_text(encoding="utf-8"))
    if run["dataset_sha256"] != dataset_digest(dataset):
        raise ValueError("The saved run belongs to a different dataset. Restore the original bank and key.")
    questions = json.loads((dataset / "questions.json").read_text(encoding="utf-8"))
    truth = json.loads((dataset / "ground_truth.json").read_text(encoding="utf-8"))
    rows = score_benchmark(questions, truth, run)
    for filename, records in (("evaluation_runs.csv", rows), ("evaluation_summary.csv", summarize(rows))):
        columns = list(dict.fromkeys(name for record in records for name in record))
        with (results / filename).open("w", newline="", encoding="utf-8") as output:
            writer = csv.DictWriter(output, fieldnames=columns)
            writer.writeheader()
            writer.writerows(records)
    print(f"Scored {len(rows)} responses in {results}. Flagged {sum(r['needs_review'] for r in rows)} for review.")
    if run["model"] == "mock":
        print("Mock run only. The mock echoes evidence, so these scores cannot measure model quality.")
