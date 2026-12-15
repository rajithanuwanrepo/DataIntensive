"""Save masked and unmasked answers and evidence for the evaluation questions."""

import argparse
import json
from contextlib import nullcontext
from os import SEEK_END
from pathlib import Path
from textwrap import indent
from time import sleep
from typing import BinaryIO

from his_rag.evaluation.evaluator import MODES, dataset_digest, write_scores
from his_rag.graph.neo4j_repository import Neo4jRepository
from his_rag.privacy.stencil_loader import load_stencil
from his_rag.rag.llm_client import create_llm_client
from his_rag.rag.rag_pipeline import RAGPipeline

ROOT = Path(__file__).resolve().parents[1]


# Keep the closing delimiters on disk between questions so a partial run is readable.
OBJECT_END = b"\n}\n"
ARRAY_END = b"\n]\n"
MODE_END = b"\n  ]" + OBJECT_END


def _extend_json(stream: BinaryIO, ending: bytes, content: str) -> None:
    """Insert before the known UTF-8 suffix without rereading earlier records."""
    stream.seek(-len(ending), SEEK_END)
    stream.write(content.encode("utf-8") + ending)
    stream.flush()


def _run_mode(
    pipeline: RAGPipeline, questions: list[dict[str, str]], mode: str,
    results_dir: Path, responses: BinaryIO | None,
) -> None:
    mask = mode == "masking_on"
    if responses is not None:
        _extend_json(responses, OBJECT_END, f',\n  "{mode}": [\n  ]')

    with (
        (results_dir / f"{mode}.txt").open("w", encoding="utf-8") as report,
        (results_dir / f"{mode}.json").open("wb") as evidence,
    ):
        evidence.write(b"[" + ARRAY_END)
        evidence.flush()
        for index, item in enumerate(questions):
            qid = item["question_id"]
            result = pipeline.ask(item["question"], item["patient_id"], mask=mask)
            metrics = result["metrics"]
            elapsed = metrics["elapsed_seconds"]
            separator = ",\n" if index else "\n"

            if responses is not None:
                response = {
                    "question_id": qid, "answer": result["answer"],
                    "context": result["context"], **metrics,
                }
                payload = json.dumps(response, ensure_ascii=False, indent=2)
                _extend_json(responses, MODE_END, separator + indent(payload, "    "))

            record = {"question_id": qid, "evidence": result["evidence"], "metrics": metrics}
            payload = json.dumps(record, ensure_ascii=False, indent=2)
            _extend_json(evidence, ARRAY_END, separator + indent(payload, "  "))

            if index:
                report.write("\n")
            report.write(f'{qid}\nExecution time: {elapsed:.3f} s\n{result["answer"]}\n')
            report.flush()
            print(f"{mode} | {qid} | pipeline.ask took {elapsed:.3f} s", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--benchmark", action="store_true", help="Use the generated clerk question bank")
    parser.add_argument("--figures", action="store_true", help="Render research figures after benchmark scoring")
    args = parser.parse_args()
    if args.figures:
        if not args.benchmark:
            parser.error("--figures requires --benchmark")
        try:
            from his_rag.evaluation.figures import generate_figures
        except ImportError as exc:
            parser.error(f"{exc}. Install figure dependencies with python -m pip install -e '.[figures]'")
    question_dir = ROOT / "data" / "evaluation"
    results_dir = ROOT / "results"
    if args.benchmark:
        question_dir /= "generated"
        results_dir /= "benchmark"
    questions = json.loads((question_dir / "questions.json").read_text(encoding="utf-8"))
    llm = create_llm_client()
    if args.benchmark:
        run = {"model": getattr(llm, "model", "mock"), "dataset_sha256": dataset_digest(question_dir)}
    repository = Neo4jRepository()
    try:
        pipeline = RAGPipeline(
            repository,
            load_stencil(ROOT / "config" / "stencils" / "outpatient_clerk.json"),
            llm=llm,
        )
        results_dir.mkdir(parents=True, exist_ok=True)
        response_path = results_dir / "responses.json"
        with (response_path.open("wb") if args.benchmark else nullcontext()) as responses:
            if responses is not None:
                responses.write(json.dumps(run, ensure_ascii=False, indent=2).encode("utf-8") + b"\n")
            for mode in MODES:
                _run_mode(pipeline, questions, mode, results_dir, responses)
                if mode == "masking_on":
                    print("Starting the unmasked run in 5 seconds.", flush=True)
                    sleep(5)
    finally:
        repository.close()
    if args.benchmark:
        write_scores(question_dir, results_dir)
        if args.figures:
            generate_figures(results_dir)


if __name__ == "__main__":
    main()
