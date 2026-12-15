"""Render benchmark figures from evaluation_runs.csv and evaluation_summary.csv."""

import argparse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results-dir", type=Path, default=ROOT / "results" / "benchmark")
    parser.add_argument("--output-dir", type=Path, help="Defaults to figures/ under the results directory")
    args = parser.parse_args()
    try:
        from his_rag.evaluation.figures import generate_figures

        generate_figures(args.results_dir, args.output_dir)
    except ImportError as exc:
        parser.error(f"{exc}. Install figure dependencies with python -m pip install -e '.[figures]'")
    except FileNotFoundError as exc:
        parser.error(f"Missing {exc.filename}. Run scripts/run_evaluation.py --benchmark first.")
    except (KeyError, ValueError) as exc:
        parser.error(f"Invalid benchmark reports: {exc}")


if __name__ == "__main__":
    main()
