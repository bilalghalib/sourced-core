"""The `sourced-core try` measurement bench.

Scores candidate judges against a small project gold file (`eval.jsonl`), ranking by
wrong claims first (a missed label costs nothing; a wrong claim costs trust).
"""

from __future__ import annotations

import json
import pathlib
import statistics
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from .check import check_quote
from .judges import JudgeStats, split_sentences
from .models import ProposedClaim, Source
from .settings import Frame, LabelSpec

JudgeFn = Callable[[Source, Frame], list[ProposedClaim]]


@dataclass
class TryRow:
    judge: str
    found: int
    total_expected: int
    wrong_claims: int
    empty_left_alone: int
    total_empty: int
    quotes_clean: int
    quotes_total: int
    p50_ms: float
    p95_ms: float
    cost_per_1k: float
    escalated_pct: Optional[float] = None

    @property
    def recall_pct(self) -> float:
        return round(100.0 * self.found / self.total_expected, 1) if self.total_expected else 100.0

    @property
    def quotes_clean_pct(self) -> float:
        return round(100.0 * self.quotes_clean / self.quotes_total, 1) if self.quotes_total else 100.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "judge": self.judge,
            "found": f"{self.found}/{self.total_expected}",
            "recall_pct": self.recall_pct,
            "wrong_claims": self.wrong_claims,
            "empty_left_alone": f"{self.empty_left_alone}/{self.total_empty}",
            "quotes_clean_pct": self.quotes_clean_pct,
            "p50_ms": self.p50_ms,
            "p95_ms": self.p95_ms,
            "cost_per_1k": self.cost_per_1k,
            "escalated_pct": self.escalated_pct,
        }


def load_eval_jsonl(path: str | pathlib.Path) -> tuple[list[dict[str, Any]], Frame]:
    rows: list[dict[str, Any]] = []
    seen_labels: dict[str, None] = {}
    for line in pathlib.Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        obj = json.loads(line)
        rows.append(obj)
        for exp in obj.get("expected") or []:
            seen_labels[str(exp["label"])] = None
    frame = Frame(pick="many", labels=[LabelSpec(name=k) for k in seen_labels])
    return rows, frame


def evaluate_judges(
    rows: list[dict[str, Any]],
    frame: Frame,
    judges: dict[str, tuple[JudgeFn, Optional[JudgeStats]]],
) -> list[TryRow]:
    results: list[TryRow] = []
    for name, (fn, stats) in judges.items():
        found = 0
        total_expected = 0
        wrong_claims = 0
        empty_left_alone = 0
        total_empty = 0
        quotes_clean = 0
        quotes_total = 0
        latencies_ms: list[float] = []

        for idx, row in enumerate(rows):
            src = Source(id=str(row.get("id") or f"eval_{idx+1}"), kind=row.get("kind", "text"), text=str(row["text"]))
            sents = split_sentences(src.text)
            expected_set = {
                (str(e["label"]), str(e.get("polarity", "affirms")))
                for e in (row.get("expected") or [])
            }
            total_expected += len(expected_set)
            if not expected_set:
                total_empty += 1

            t0 = time.perf_counter()
            proposals = fn(src, frame)
            latencies_ms.append((time.perf_counter() - t0) * 1000.0)

            pred_set: set[tuple[str, str]] = set()
            for prop in proposals:
                pred_set.add((prop.label, prop.polarity))
                for n in prop.sentence_numbers:
                    quotes_total += 1
                    if 1 <= n <= len(sents):
                        res = check_quote(src, sents[n - 1])
                        if res.outcome in ("exact", "normalised"):
                            quotes_clean += 1
                for qt in prop.proposed_quotes:
                    quotes_total += 1
                    res = check_quote(src, qt)
                    if res.outcome in ("exact", "normalised"):
                        quotes_clean += 1

            found += len(expected_set & pred_set)
            wrong_claims += len(pred_set - expected_set)
            if not expected_set and not pred_set:
                empty_left_alone += 1

        lat_sorted = sorted(latencies_ms) or [0.0]
        p50 = round(statistics.median(lat_sorted), 1)
        p95 = round(lat_sorted[min(len(lat_sorted) - 1, int(0.95 * len(lat_sorted)))], 1)
        cost_1k = round((stats.cost_usd / max(1, len(rows))) * 1000.0, 4) if stats else 0.0
        esc_pct = (
            round(100.0 * stats.escalated / max(1, stats.total_calls), 1)
            if (stats and stats.escalated > 0)
            else None
        )
        results.append(
            TryRow(
                judge=name,
                found=found,
                total_expected=total_expected,
                wrong_claims=wrong_claims,
                empty_left_alone=empty_left_alone,
                total_empty=total_empty,
                quotes_clean=quotes_clean,
                quotes_total=quotes_total,
                p50_ms=p50,
                p95_ms=p95,
                cost_per_1k=cost_1k,
                escalated_pct=esc_pct,
            )
        )

    # Rank by fewest wrong claims first, then highest recall, then fastest p50
    results.sort(key=lambda r: (r.wrong_claims, -r.found, r.p50_ms))
    return results


def format_try_table(rows: list[TryRow]) -> str:
    header = f"{'Judge':<28} {'Found':<14} {'Wrong':<7} {'Empty OK':<10} {'Quotes Clean':<13} {'Speed (p50/p95)':<18} {'Cost/1k'}"
    sep = "-" * len(header)
    lines = [header, sep]
    for r in rows:
        found_s = f"{r.found}/{r.total_expected} ({r.recall_pct:.0f}%)"
        empty_s = f"{r.empty_left_alone}/{r.total_empty}" if r.total_empty else "—"
        q_s = f"{r.quotes_clean_pct:.0f}%" if r.quotes_total else "—"
        spd_s = f"{r.p50_ms:.0f}/{r.p95_ms:.0f} ms"
        cost_s = f"${r.cost_per_1k:.3f}" + (f" ({r.escalated_pct:.0f}% esc)" if r.escalated_pct is not None else "")
        lines.append(f"{r.judge:<28} {found_s:<14} {r.wrong_claims:<7} {empty_s:<10} {q_s:<13} {spd_s:<18} {cost_s}")
    return "\n".join(lines)
