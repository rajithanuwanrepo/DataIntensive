"""Efficiency measurements and matched input token savings."""

from __future__ import annotations

from typing import Any

MEASUREMENTS = (
    "input_tokens", "output_tokens", "cached_input_tokens",
    "retrieval_seconds", "stencil_seconds", "llm_request_seconds",
    "model_load_seconds", "prompt_eval_seconds", "llm_generation_seconds",
    "elapsed_seconds",
)
EFFICIENCY_METRICS = {*MEASUREMENTS, "total_tokens", "input_tokens_saved", "input_token_reduction"}


def efficiency_metrics(
    response: dict[str, Any], baseline: dict[str, Any] | None,
) -> dict[str, int | float | None]:
    """Only masked rows carry a comparison with the same unmasked question."""
    metrics = {name: response.get(name) for name in MEASUREMENTS}
    inputs, outputs = metrics["input_tokens"], metrics["output_tokens"]
    metrics["total_tokens"] = inputs + outputs if inputs is not None and outputs is not None else None
    reference = baseline.get("input_tokens") if baseline is not None else None
    saved = reference - inputs if reference is not None and inputs is not None else None
    metrics["input_tokens_saved"] = saved
    metrics["input_token_reduction"] = saved / reference if saved is not None and reference else None
    return metrics
