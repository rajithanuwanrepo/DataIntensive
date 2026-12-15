"""Regenerate the role-specific question bank without running Neo4j or an LLM."""

import json
from pathlib import Path

from his_rag.evaluation.question_generator import generate_dataset
from his_rag.privacy.stencil_loader import load_stencil

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    source = ROOT / "data" / "synthetic"
    output = ROOT / "data" / "evaluation" / "generated"
    patients = json.loads((source / "patients.json").read_text(encoding="utf-8"))
    events = json.loads((source / "events.json").read_text(encoding="utf-8"))
    stencil = load_stencil(ROOT / "config" / "stencils" / "outpatient_clerk.json")
    questions, truth = generate_dataset(patients, events, stencil)
    output.mkdir(parents=True, exist_ok=True)
    for name, rows in (("questions.json", questions), ("ground_truth.json", truth)):
        (output / name).write_text(json.dumps(rows, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Generated {len(questions)} questions and {len(truth)} keys for {len(patients)} patients in {output}")


if __name__ == "__main__":
    main()
