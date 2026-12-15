"""Deterministic answer metrics. All rates are fractions in [0, 1]."""

from __future__ import annotations

from datetime import datetime
from itertools import combinations
import json
import re

EVENT_ID = re.compile(r"(?<![\w-])E-\d+(?:-[a-z0-9]+)*(?![\w-])", re.I)
EMPTY_LIST = re.compile(
    r"(?:\[\s*\]|none|no (?:matching |cancelled )?(?:events?|appointments?|event ids)(?: found)?)",
    re.I,
)


def term_recall(answer: str, expected_terms: list[str]) -> float:
    if not expected_terms:
        return 1.0
    normalized = answer.casefold()
    return sum(term.casefold() in normalized for term in expected_terms) / len(expected_terms)


def _clean(answer: str) -> str:
    text = re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", answer, flags=re.I)
    return text.strip(" \t\r\n.*`'\"").casefold()


def _ids(answer: str) -> tuple[list[str], bool]:
    text = _clean(answer)
    if re.search(r"\b(?:not|except|excluding|insufficient|cannot)\b", text):
        return [], False
    ids = [token.upper() for token in EVENT_ID.findall(text)]
    explicit_empty = EMPTY_LIST.fullmatch(text) is not None
    return ids, bool(ids) or explicit_empty


def event_metrics(answer: str, expected: list[str]) -> dict[str, float]:
    ids, parsed = _ids(answer)
    actual, target = set(ids), set(expected)
    hits = len(actual & target)
    # Only explicit empty answers receive credit for an empty reference.
    exact = int(parsed and actual == target)
    return {
        "event_precision": hits / len(actual) if actual else exact,
        "event_recall": hits / len(target) if target else exact,
        "event_f1": 2 * hits / (len(actual) + len(target)) if actual or target else exact,
        "event_exact": exact,
        "needs_review": int(not parsed or len(ids) != len(actual)),
    }


def temporal_metrics(answer: str, expected: list[str]) -> dict[str, float]:
    ids, parsed = _ids(answer)
    positions = {}
    for i, event_id in enumerate(ids):
        positions.setdefault(event_id, i)
    correct = sum(
        a in positions and b in positions and positions[a] < positions[b]
        for a, b in combinations(expected, 2)
    )
    pairs = len(expected) * (len(expected) - 1) // 2
    exact = int(parsed and ids == expected)
    return {
        "temporal_exact": exact,
        "temporal_pairwise": correct / pairs if pairs else exact,
        "needs_review": int(not parsed or len(ids) != len(positions)),
    }


def _property_value(answer: str, template: str) -> str | bool | None:
    """Extract one scalar without looking for the expected answer in the text."""
    text = _clean(answer)
    if text.startswith("{"):
        try:
            obj = json.loads(text)
        except ValueError:
            return None
        if len(obj) != 1:
            return None
        text = _clean(str(next(iter(obj.values()))))
    text = re.sub(r'["*`]', "", text)
    if template == "is_pending":
        # A leading yes/no is unambiguous unless the explanation contradicts it.
        match = re.match(r"^(yes|no|true|false)\b", text)
        if not match:
            return None
        value = match[1] in {"yes", "true"}
        rest = text[match.end():]
        if not rest:
            return value
        explanation = re.fullmatch(
            r"[,.!\s-]+(?:(?:it|(?:the )?appointment(?: apt-[\w-]+)?) is )?"
            r"(not pending|pending|completed|cancelled)", rest,
        )
        if not explanation or value != (explanation[1] == "pending"):
            return None
        return value
    if re.search(r"\b(?:not|isn't|unknown|either|or|but|maybe|possibly)\b", text):
        return None
    # Accept short single-value statements as well as bare scalars.
    text = re.sub(r"^(?:the )?(?:appointment |order )?(?:status|id|date|answer)"
                  r"(?: (?:of|for) (?:event |appointment )?[a-z0-9-]+)?\s*(?:is |: ?)", "", text)
    text = re.sub(r"^(?:the )?(?:appointment |order |event )?(?:apt-|e-)[\w-]+ is ", "", text)
    text = re.sub(r"^(?:it|the appointment|the order) is ", "", text)
    if template == "appointment_id":
        return text if re.fullmatch(r"apt-\d+(?:-[\w]+)*", text) else None
    if template == "scheduled_date":
        text = re.sub(r"^(?:scheduled (?:for|on) |on )", "", text).removesuffix(" utc")
        for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%B %d, %Y", "%b %d, %Y", "%d %B %Y"):
            try:
                return datetime.strptime(text, fmt).date().isoformat()
            except ValueError:
                continue
        return None
    return text if re.fullmatch(r"[a-z][a-z_-]*", text) else None


def property_metrics(answer: str, expected: str | bool, template: str) -> dict[str, int]:
    actual = _property_value(answer, template)
    target = expected.casefold() if isinstance(expected, str) else expected
    return {"property_accuracy": int(actual == target), "needs_review": int(actual is None)}
