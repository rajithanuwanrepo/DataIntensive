import csv
import json
from pathlib import Path
import sys
from unittest.mock import Mock

import pytest


@pytest.mark.parametrize("benchmark", [True, False])
@pytest.mark.parametrize("interrupt", [True, False])
def test_results_are_visible_before_the_next_call(tmp_path, monkeypatch, benchmark, interrupt):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    from scripts import run_evaluation as runner

    dataset = tmp_path / "data/evaluation"
    results = tmp_path / "results"
    if benchmark:
        dataset /= "generated"
        results /= "benchmark"
    dataset.mkdir(parents=True)
    questions = [
        {"question_id": qid, "question": qid, "patient_id": "P-1",
         "category": "property", "template": "status"}
        for qid in ("Q-1", "Q-2")
    ]
    truth = [{"question_id": q["question_id"], "evaluation_method": "exact_match",
              "expected_answer": "pending"} for q in questions]
    (dataset / "questions.json").write_text(json.dumps(questions))
    (dataset / "ground_truth.json").write_text(json.dumps(truth))
    monkeypatch.setattr(runner, "ROOT", tmp_path)
    monkeypatch.setattr(sys, "argv", ["run_evaluation.py"] + (["--benchmark"] if benchmark else []))
    monkeypatch.setattr(runner, "sleep", lambda _: None)
    monkeypatch.setattr(runner, "load_stencil", lambda _: {})
    monkeypatch.setattr(runner, "create_llm_client", lambda: Mock(model="tést"))
    repository = Mock()
    monkeypatch.setattr(runner, "Neo4jRepository", lambda: repository)
    pipeline = Mock()
    monkeypatch.setattr(runner, "RAGPipeline", lambda *a, **kw: pipeline)

    def check(mode, count):
        ids = ["Q-1", "Q-2"][:count]
        evidence = json.loads((results / f"{mode}.json").read_text())
        assert [entry["question_id"] for entry in evidence] == ids
        assert all(entry["evidence"] == {"label": "café"} for entry in evidence)
        text = "\n\n".join(f"{qid}\nExecution time: 1.250 s\npending" for qid in ids)
        assert (results / f"{mode}.txt").read_text() == text + "\n"
        if benchmark:
            run = json.loads((results / "responses.json").read_text())
            assert run["model"] == "tést"
            assert [entry["question_id"] for entry in run[mode]] == ids
            assert all(entry["context"] == 'café "test"\n' for entry in run[mode])
        else:
            assert not (results / "responses.json").exists()

    def ask(question, patient, *, mask):
        if question == "Q-2":
            check("masking_on" if mask else "masking_off", 1)
            if interrupt and not mask:
                raise KeyboardInterrupt
        return {"answer": "pending", "evidence": {"label": "café"},
                "context": 'café "test"\n', "metrics": {"elapsed_seconds": 1.25}}

    pipeline.ask.side_effect = ask
    if interrupt:
        with pytest.raises(KeyboardInterrupt):
            runner.main()
    else:
        runner.main()
    check("masking_on", 2)
    check("masking_off", 1 if interrupt else 2)
    repository.close.assert_called_once()
    csv_path = results / "evaluation_runs.csv"
    if benchmark and not interrupt:
        with csv_path.open() as source:
            assert len(list(csv.DictReader(source))) == 4
    else:
        assert not csv_path.exists()
