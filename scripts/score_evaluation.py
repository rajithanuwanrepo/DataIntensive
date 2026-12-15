"""Rescore saved benchmark responses offline, without querying Neo4j or a model."""

import argparse
from pathlib import Path

from his_rag.evaluation.evaluator import write_scores

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results-dir", type=Path, default=ROOT / "results" / "benchmark")
    args = parser.parse_args()
    if not (args.results_dir / "responses.json").is_file():
        parser.error("No responses.json found. Run scripts/run_evaluation.py --benchmark first.")
    try:
        write_scores(ROOT / "data" / "evaluation" / "generated", args.results_dir)
    except (ValueError, KeyError) as exc:
        parser.error(f"Invalid benchmark data: {exc}")


if __name__ == "__main__":
    main()
