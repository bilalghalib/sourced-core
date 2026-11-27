"""Pluggable judges behind `JudgeFn = Callable[[Source, Frame], list[ProposedClaim]]`.

No judge ships as a silent default — every judge earns its place via `sourced-core try`.
Zero heavy dependencies are imported at module load.
"""

from __future__ import annotations

import json
import os
import re
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from .models import ProposedClaim, Source
from .settings import Frame

_NEGATION_RE = re.compile(r"\b(not|never|no|don't|doesn't|didn't|won't|can't|cannot|isn't|aren't|neither|nor)\b", re.I)
_SENT_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n+")


@dataclass
class JudgeStats:
    cost_usd: float = 0.0
    escalated: int = 0
    total_calls: int = 0


def split_sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENT_SPLIT_RE.split(text.strip()) if s.strip()]


def make_keyword_judge(keywords_by_label: Optional[dict[str, list[str]]] = None) -> Callable[[Source, Frame], list[ProposedClaim]]:
    """Zero-cost local floor judge for offline tests and `try` sanity baselines."""

    def _judge(source: Source, frame: Frame) -> list[ProposedClaim]:
        sents = split_sentences(source.text)
        out: list[ProposedClaim] = []
        for idx, sent in enumerate(sents, 1):
            low = sent.lower()
            for spec in frame.labels:
                terms = (keywords_by_label or {}).get(spec.name) or [
                    tok for tok in re.split(r"[._\-\s]+", spec.name.lower()) if len(tok) > 2
                ]
                if any(re.search(rf"\b{re.escape(t)}\b", low) for t in terms):
                    polarity = "denies" if _NEGATION_RE.search(low) else "affirms"
                    out.append(
                        ProposedClaim(
                            label=spec.name,
                            polarity=polarity,
                            sentence_numbers=[idx],
                            confidence=0.6,
                            reason="keyword match",
                            judge="keyword_baseline",
                        )
                    )
        return out

    return _judge


def make_numbered_llm_judge(
    *,
    model: str = "google/gemini-2.5-flash-lite",
    api_url: str = "https://openrouter.ai/api/v1/chat/completions",
    api_key_env: str = "OPENROUTER_API_KEY",
    stats: Optional[JudgeStats] = None,
    transport: Optional[Callable[[str, dict[str, Any]], dict[str, Any]]] = None,
) -> Callable[[Source, Frame], list[ProposedClaim]]:
    """LLM judge shown numbered sentences `[1] ...` so it points instead of typing quotes."""

    def _call(prompt: str) -> dict[str, Any]:
        payload = {
            "model": model,
            "temperature": 0.0,
            "messages": [{"role": "user", "content": prompt}],
        }
        if transport is not None:
            return transport(api_url, payload)
        key = os.environ.get(api_key_env, "")
        if not key:
            raise RuntimeError(f"Missing {api_key_env} for llm judge ({model})")
        req = urllib.request.Request(
            api_url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=45) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def _judge(source: Source, frame: Frame) -> list[ProposedClaim]:
        sents = split_sentences(source.text)
        if not sents:
            return []
        numbered = "\n".join(f"[{i}] {s}" for i, s in enumerate(sents, 1))
        labels_txt = "\n".join(f"- {l.name}" + (f": {l.description}" if l.description else "") for l in frame.labels)
        prompt = (
            "Read the numbered sentences from one speaker. Return ONLY a JSON array of claims.\n"
            "Return [] if the speaker is making small talk or none of the labels apply.\n"
            "Each item: {\"label\": \"<exact label>\", \"polarity\": \"affirms\"|\"denies\", "
            "\"sentence_numbers\": [1], \"confidence\": 0.0-1.0, \"reason\": \"short\"}\n"
            "NEVER invent quotes; ONLY point to sentence numbers.\n\n"
            f"LABELS (pick: {frame.pick}):\n{labels_txt}\n\nSENTENCES:\n{numbered}"
        )
        raw = _call(prompt)
        if stats is not None:
            stats.total_calls += 1
            usage = raw.get("usage") or {}
            stats.cost_usd += float(usage.get("cost") or 0.0)
        content = (((raw.get("choices") or [{}])[0].get("message") or {}).get("content")) or "[]"
        m = re.search(r"\[[\s\S]*\]", content)
        items = json.loads(m.group(0)) if m else []
        out: list[ProposedClaim] = []
        for it in items if isinstance(items, list) else []:
            if not isinstance(it, dict) or not it.get("label"):
                continue
            nums = [int(n) for n in (it.get("sentence_numbers") or []) if isinstance(n, int) or str(n).isdigit()]
            pol = "denies" if str(it.get("polarity", "affirms")).lower() == "denies" else "affirms"
            out.append(
                ProposedClaim(
                    label=str(it["label"]),
                    polarity=pol,
                    sentence_numbers=nums,
                    confidence=min(max(float(it.get("confidence") or 0.7), 0.0), 1.0),
                    reason=str(it.get("reason") or ""),
                    judge=f"llm:{model}",
                )
            )
        return out

    return _judge


def make_cascade_judge(
    fast_fn: Callable[[Source, Frame], list[ProposedClaim]],
    llm_fn: Callable[[Source, Frame], list[ProposedClaim]],
    *,
    low_band: float = 0.35,
    high_band: float = 0.80,
    escalate_negation: bool = True,
    stats: Optional[JudgeStats] = None,
) -> Callable[[Source, Frame], list[ProposedClaim]]:
    """Run `fast_fn` first; escalate uncertain band or negated turns to `llm_fn`."""

    def _judge(source: Source, frame: Frame) -> list[ProposedClaim]:
        if stats is not None:
            stats.total_calls += 1
        fast_out = fast_fn(source, frame)
        uncertain = any(low_band <= c.confidence <= high_band for c in fast_out)
        has_neg = escalate_negation and bool(_NEGATION_RE.search(source.text))
        if uncertain or has_neg:
            if stats is not None:
                stats.escalated += 1
            return llm_fn(source, frame)
        return fast_out

    return _judge
