"""End-to-end privacy-filtered retrieval and answer generation."""

from __future__ import annotations

from time import perf_counter

from his_rag.graph.graph_repository import GraphRepository
from his_rag.privacy.stencil_engine import apply_stencil_to_subgraph
from his_rag.rag.context_builder import build_context
from his_rag.rag.llm_client import LLMClient, MockLLMClient, generate_with_metrics
from his_rag.rag.prompt_builder import build_prompt
from his_rag.retrieval.evidence_retriever import retrieve_evidence
from his_rag.retrieval.query_analyzer import analyze_query


class RAGPipeline:
    def __init__(self, repository: GraphRepository, stencil: dict[str, object], llm: LLMClient | None = None) -> None:
        self.repository = repository
        self.stencil = stencil
        self.llm = llm or MockLLMClient()

    def ask(
        self, question: str, patient_id: str | None = None, *, mask: bool = True,
    ) -> dict[str, object]:
        started = perf_counter()
        query = analyze_query(question)
        selected_patient = patient_id or query["patient_id"]
        retrieval_started = perf_counter()
        raw_evidence = retrieve_evidence(selected_patient, self.repository)
        retrieved = perf_counter()
        if mask is not False:
            evidence = apply_stencil_to_subgraph(raw_evidence, self.stencil)
            stencil_seconds = perf_counter() - retrieved
        else:
            evidence = raw_evidence
            stencil_seconds = 0.0

        context = build_context(evidence)
        prompt = build_prompt(question, context)
        request_started = perf_counter()
        generation = generate_with_metrics(self.llm, prompt)
        finished = perf_counter()
        metrics = {
            "retrieval_seconds": retrieved - retrieval_started,
            "stencil_seconds": stencil_seconds,
            "llm_request_seconds": finished - request_started,
            "elapsed_seconds": finished - started,
            "input_tokens": generation.input_tokens,
            "output_tokens": generation.output_tokens,
            "cached_input_tokens": generation.cached_input_tokens,
            "model_load_seconds": generation.model_load_seconds,
            "prompt_eval_seconds": generation.prompt_eval_seconds,
            "llm_generation_seconds": generation.llm_generation_seconds,
        }
        return {"answer": generation.answer, "evidence": evidence, "context": context, "metrics": metrics}
