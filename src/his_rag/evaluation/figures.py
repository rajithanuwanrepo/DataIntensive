"""Paired, print-sized benchmark figures from the two scored CSV reports."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from math import isclose
from pathlib import Path

import matplotlib as mpl
from matplotlib.figure import Figure
from matplotlib.ticker import MaxNLocator, PercentFormatter
import numpy as np

MODES = ("masking_off", "masking_on")
COLORS = ("#99500C", "#006BA6")
INK, MUTED, RULE = "#182E41", "#455A6B", "#D8E0E6"
ACCURACY = [
    ("Event precision", "event", "event_precision"),
    ("Event recall", "event", "event_recall"),
    ("Event F1", "event", "event_f1"),
    ("Exact event set", "event", "event_exact"),
    ("Property accuracy", "property", "property_accuracy"),
    ("Exact timeline", "temporal", "temporal_exact"),
    ("Correctly ordered pairs", "temporal", "temporal_pairwise"),
]
PRIVACY = [
    ("data protection - context", "privacy", "context_protection"),
    ("data protection - answer", "privacy", "answer_protection"),
    ("overall data protection - context", "all", "any_context_leakage"),
    ("overall data protection - answer", "all", "any_answer_leakage"),
]
LATENCY = [
    ("Overall", "all"), ("Events", "event"), ("Properties", "property"),
    ("Temporal", "temporal"), ("Privacy", "privacy"),
]


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as source:
        return list(csv.DictReader(source))


@dataclass
class Sample:
    patients: list[str]
    values: np.ndarray  # One matched question per row, columns off and on.


class Reports:
    """Validate identities and summary statistics before forming complete pairs."""

    def __init__(self, directory: Path):
        runs = _read(directory / "evaluation_runs.csv")
        summary = _read(directory / "evaluation_summary.csv")
        models = {r["model"] for r in runs + summary}
        if len(models) != 1 or not runs or not summary:
            raise ValueError("Expected two nonempty reports for the same model")
        self.model = models.pop()
        self.summary = {(r["mode"], r["category"], r["metric"]): r for r in summary}
        if len(self.summary) != len(summary):
            raise ValueError("Duplicate summary rows")
        paired = {}
        for row in runs:
            qid, mode = row["question_id"], row["mode"]
            modes = paired.setdefault(qid, {})
            if mode not in MODES or mode in modes or not qid or not row["patient_id"]:
                raise ValueError(f"Invalid or duplicate run for {qid} {mode}")
            modes[mode] = row
        self.pairs = []
        for qid, modes in sorted(paired.items()):
            if len(modes) != 2:
                raise ValueError(f"Missing masking mode for {qid}")
            off, on = (modes[m] for m in MODES)
            if any(off[k] != on[k] for k in ("patient_id", "category", "template")):
                raise ValueError(f"Mismatched question metadata for {qid}")
            self.pairs.append((off, on))
        self.flagged = sum(r.get("needs_review") == "1" for r in runs)

    def sample(self, metric: str, category: str = "all", *, rate: bool = False) -> Sample:
        rows = [pair for pair in self.pairs if category == "all" or pair[0]["category"] == category]
        data = np.full((len(rows), 2), np.nan)
        for i, pair in enumerate(rows):
            for j, row in enumerate(pair):
                raw = row.get(metric, "")
                if not raw and not rate:
                    continue
                if not raw:
                    raise ValueError(f"Missing {metric} for {row['question_id']}")
                value = float(raw)
                if not np.isfinite(value) or value < 0 or (rate and value > 1):
                    raise ValueError(f"Invalid {metric} for {row['question_id']}")
                data[i, j] = value
        for mode, column in zip(MODES, data.T):
            values = column[np.isfinite(column)]
            stat = self.summary.get((mode, category, metric))
            if not len(values) and stat is None:
                continue
            if (not stat or not len(values) or int(stat["n"]) != len(values)
                    or not isclose(float(stat["mean"]), float(values.mean()), abs_tol=1e-10)):
                raise ValueError(f"CSV reports disagree for {mode} / {category} / {metric}")
        keep = np.isfinite(data).all(axis=1)
        patients = [pair[0]["patient_id"] for pair, ok in zip(rows, keep) if ok]
        return Sample(patients, data[keep])


def _interval(sample: Sample) -> tuple[np.ndarray, np.ndarray] | None:
    """Resample patient clusters with replacement, keeping the two modes paired."""
    patients, index = np.unique(sample.patients, return_inverse=True)
    n = len(patients)
    if n < 2:
        return None
    totals = np.zeros((n, 2))
    np.add.at(totals, index, sample.values)
    counts = np.bincount(index)
    weights = np.random.default_rng(5205).multinomial(n, np.full(n, 1 / n), size=5000)
    means = (weights @ totals) / (weights @ counts)[:, None]
    low, high = np.quantile(means, [0.025, 0.975], axis=0)
    return low, high


def _canvas(report: Reports, title: str, height: float, note: str) -> Figure:
    fig = Figure(figsize=(7.1, height), facecolor="white")
    fig.text(.025, 1 - .24 / height, title, fontsize=12, weight="bold")
    model = "MOCK RUN  /  " + report.model if report.model == "mock" else report.model
    fig.text(.025, 1 - .46 / height, model if len(model) <= 43 else model[:40] + "…",
             color=MUTED, fontsize=8)
    for i, (label, color, marker) in enumerate(zip(("Masking off", "Masking on"), COLORS, ("o", "s"))):
        x = .61 + .19 * i
        fig.add_artist(mpl.lines.Line2D([x], [1 - .415 / height], marker=marker,
                       markerfacecolor=color if i else "white", markeredgecolor=color,
                       markersize=5, transform=fig.transFigure))
        fig.text(x + .018, 1 - .46 / height, label, fontsize=8.5)
    fig.text(.025, .11 / height, note, fontsize=7.5, color=MUTED)
    return fig


def _axis(fig: Figure, rect: list[float], limit: float):
    ax = fig.add_axes(rect)
    ax.set_xlim(0, limit)
    ax.set_yticks([])
    ax.set_axisbelow(True)
    ax.grid(axis="x", color=RULE, linewidth=.6)
    ax.tick_params(axis="x", labelsize=8, length=0, pad=5, colors=MUTED)
    ax.spines[:].set_visible(False)
    return ax


def _rates(report: Reports, title: str, specs: list[tuple[str, str, str]]) -> Figure:
    height = 1.38 + .42 * len(specs)
    fig = _canvas(report, title, height,
                  "Points show means. Lines show 95% patient bootstrap intervals when available.  n = matched questions.")
    ax = _axis(fig, [.335, .56 / height, .39, 1 - 1.38 / height], 1)
    ax.set_xticks([0, .25, .5, .75, 1])
    ax.xaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    ax.set_ylim(len(specs) - .5, -.5)
    for x, name in zip((.025, .815, .9, .975), ("Measure", "Off (%)", "On (%)", "n")):
        fig.text(x, 1 - .72 / height, name, ha="left" if x < .5 else "right",
                 fontsize=8, weight="bold", color=MUTED)
    for i, (label, category, metric) in enumerate(specs):
        sample = report.sample(metric, category, rate=True)
        if not sample.patients:
            raise ValueError(f"No questions for {category}")
        if metric.endswith("_leakage"):
            sample.values = 1 - sample.values
        means = sample.values.mean(axis=0)
        bounds = _interval(sample)
        y = 1 - (.82 + (i + .5) * .42) / height
        fig.text(.025, y, label, va="center", fontsize=8.5)
        fig.text(.975, y, str(len(sample.patients)), ha="right", va="center", fontsize=8.5)
        for j, (color, marker) in enumerate(zip(COLORS, ("o", "s"))):
            pos = i + (j - .5) * .36
            if bounds is not None:
                ax.hlines(pos, bounds[0][j], bounds[1][j], color=color, lw=1.4)
            ax.plot(means[j], pos, marker, color=color, mfc=color if j else "white",
                    ms=4.5, mew=1.2, clip_on=False)
            fig.text(.815 + .085 * j, y, f"{100 * means[j]:.1f}", color=color,
                     ha="right", va="center", fontsize=8.5)
    return fig


def _distributions(report: Reports, *, tokens: bool) -> Figure | None:
    if tokens:
        groups = [(label, report.sample(metric)) for label, metric in (
            ("Input", "input_tokens"), ("Output", "output_tokens"), ("Total", "total_tokens"))]
        title = "Tokens per question"
        inputs = groups[0][1].values
        usable = inputs[inputs[:, 0] > 0]
        if len(usable):
            reduction = np.mean(1 - usable[:, 1] / usable[:, 0])
            direction = "reduction" if reduction >= 0 else "increase"
            title += f"   /   {abs(reduction):.1%} mean input {direction} (n = {len(usable)})"
    else:
        groups = [(label, report.sample("elapsed_seconds", category)) for label, category in LATENCY]
        title = "End-to-end response latency (seconds)"
    groups = [(label, s) for label, s in groups if s.patients]
    if not groups:
        return None
    step = .95 if tokens else .65
    height = 1.38 + step * len(groups)
    note = "Boxes show the middle 50%. Whiskers reach the last value within 1.5 × IQR.  n = matched questions."
    fig = _canvas(report, title, height, note)
    for x, name in zip((.025, .865, .975), ("Measure" if tokens else "Questions", "Median", "P95")):
        fig.text(x, 1 - .72 / height, name, fontsize=8, weight="bold",
                 color=MUTED, ha="left" if x < .5 else "right")
    common_max = max(s.values.max() for _, s in groups)
    for i, (label, sample) in enumerate(groups):
        top = .82 + step * i
        depth = .59 if tokens else step
        center = 1 - (top + depth / 2) / height
        fig.text(.025, center + .10 / height, label, fontsize=9, weight="bold", va="center")
        fig.text(.025, center - .10 / height, f"n = {len(sample.patients)}", fontsize=8, color=MUTED, va="center")
        limit = (sample.values.max() if tokens else common_max) or 1
        ax = _axis(fig, [.195, 1 - (top + depth) / height, .545, depth / height], limit * 1.05)
        ax.xaxis.set_major_locator(MaxNLocator(nbins=5, integer=tokens))
        ax.set_ylim(0, 2)
        if not tokens and i < len(groups) - 1:
            ax.tick_params(labelbottom=False)
        for j, color in enumerate(COLORS):
            values = sample.values[:, j]
            pos = 1.34 if j == 0 else .66
            ax.boxplot(values, orientation="horizontal", positions=[pos], widths=.44,
                       manage_ticks=False, patch_artist=True,
                       boxprops=dict(facecolor="white" if j == 0 else "#D6EAF6", edgecolor=color),
                       medianprops=dict(color=color, linewidth=1.6),
                       capprops=dict(color=color), whiskerprops=dict(color=color),
                       flierprops=dict(marker="o", markersize=2.5, markeredgewidth=.5,
                                       markerfacecolor="none", markeredgecolor=color))
            # A circle or square marks the median even for zero-width boxes.
            ax.plot(np.median(values), pos, "s" if j else "o", color=color, ms=3.8,
                    mfc=color if j else "white", zorder=4, clip_on=False)
            p95 = np.sort(values)[int(np.ceil(.95 * len(values))) - 1]
            for x, value in ((.865, np.median(values)), (.975, p95)):
                text = f"{value:,.1f}" if tokens else f"{value:.3g}"
                fig.text(x, center + (pos - 1) * depth / (2 * height), text,
                         ha="right", va="center", fontsize=8.5, color=color)
    return fig


def generate_figures(results: Path, output: Path | None = None) -> list[Path]:
    """Export vector artwork and 600 dpi PNGs without opening a display."""
    report = Reports(results)
    output = output or results / "figures"
    if report.flagged:
        print(f"{report.flagged} responses marked for review remain in the figures.")
    if report.model == "mock":
        print("Mock run. Use these figures for workflow checks only.")
    with mpl.rc_context({
        "font.family": "DejaVu Sans", "pdf.fonttype": 42, "svg.fonttype": "none",
        "text.color": INK, "text.parse_math": False, "svg.hashsalt": "his-rag",
    }):
        figures = {
            "01_accuracy": _rates(report, "Answer accuracy", ACCURACY),
            "02_privacy": _rates(report, "Privacy protection · no detected disclosure", PRIVACY),
            "03_tokens": _distributions(report, tokens=True),
            "04_latency": _distributions(report, tokens=False),
        }
        for name, figure in figures.items():
            if figure is None and any(output.glob(f"{name}.*")):
                raise ValueError(f"Older {name} files exist but this run lacks paired data. Use a fresh output directory.")
        output.mkdir(parents=True, exist_ok=True)
        paths = []
        for name, figure in figures.items():
            if figure is None:
                print(f"Skipped {name} because no paired measurements are available.")
                continue
            for extension in ("pdf", "svg", "png"):
                path = output / f"{name}.{extension}"
                figure.savefig(path, dpi=600)
                paths.append(path)
            figure.clear()
    print(f"Wrote {len(paths)} figure files to {output}")
    return paths
