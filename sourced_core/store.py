"""SQLite store enforcing all six rules, add-only reviews, stale-on-read summaries, and review-gated uses."""

from __future__ import annotations

import csv
import json
import pathlib
import sqlite3
from typing import Callable, Optional

from .check import CheckResult, check_quote
from .models import (
    Claim,
    ClaimState,
    MessageItem,
    ProposedClaim,
    Quote,
    Review,
    Source,
    StandingClaim,
    Use,
    UseScope,
    WordTiming,
    normalize_decision,
    utc_now_iso,
)
from .settings import Frame

JudgeFn = Callable[[Source, Frame], list[ProposedClaim]]

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS sources (
    id TEXT PRIMARY KEY, sha256 TEXT NOT NULL, kind TEXT NOT NULL, text TEXT NOT NULL,
    origin TEXT NOT NULL DEFAULT '', timings_json TEXT NOT NULL DEFAULT '[]', messages_json TEXT NOT NULL DEFAULT '[]'
);
CREATE TABLE IF NOT EXISTS quotes (
    id TEXT PRIMARY KEY, source TEXT NOT NULL REFERENCES sources(id), start_char INTEGER NOT NULL,
    end_char INTEGER NOT NULL, text TEXT NOT NULL, before_text TEXT NOT NULL DEFAULT '',
    after_text TEXT NOT NULL DEFAULT '', start_sec REAL, end_sec REAL, message_id TEXT,
    match_kind TEXT NOT NULL, diff TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS claims (
    id TEXT PRIMARY KEY, label TEXT NOT NULL, polarity TEXT NOT NULL CHECK (polarity IN ('affirms', 'denies')),
    quotes_json TEXT NOT NULL DEFAULT '[]', wording TEXT NOT NULL DEFAULT '', cites_json TEXT NOT NULL DEFAULT '[]',
    unanticipated INTEGER NOT NULL DEFAULT 0, confidence REAL NOT NULL DEFAULT 0.0,
    reason TEXT NOT NULL DEFAULT '', judge TEXT NOT NULL DEFAULT '', made_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reviews (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT UNIQUE NOT NULL, claim TEXT NOT NULL REFERENCES claims(id),
    who TEXT NOT NULL, role TEXT NOT NULL,
    decision TEXT NOT NULL CHECK (decision IN ('confirmed', 'corrected', 'not_true', 'wrong_goal')),
    corrected_value TEXT, made_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS uses (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT UNIQUE NOT NULL, claim TEXT NOT NULL REFERENCES claims(id),
    scope TEXT NOT NULL CHECK (scope IN ('private', 'project', 'public')), who TEXT NOT NULL,
    made_at TEXT NOT NULL, withdrawn_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_quotes_source ON quotes(source);
CREATE INDEX IF NOT EXISTS idx_claims_label ON claims(label);
CREATE INDEX IF NOT EXISTS idx_reviews_claim ON reviews(claim, seq);
CREATE INDEX IF NOT EXISTS idx_uses_claim ON uses(claim, seq);
"""

REVIEW_SHEET_FIELDS = [
    "claim_id", "state", "match_kind", "label", "polarity", "wording", "confidence",
    "source_id", "start_sec", "end_sec", "quote_text", "diff", "speaker_standing", "decision", "corrected_value",
]


class Store:
    """One SQLite file per project."""

    def __init__(self, path: str | pathlib.Path) -> None:
        self.path = pathlib.Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path))
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON;")
        self.conn.executescript(SCHEMA_SQL)
        # Migrate existing 0.1.0 DBs lacking `unanticipated` column gracefully
        cols = {r[1] for r in self.conn.execute("PRAGMA table_info(claims)").fetchall()}
        if "unanticipated" not in cols:
            self.conn.execute("ALTER TABLE claims ADD COLUMN unanticipated INTEGER NOT NULL DEFAULT 0")
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    def add_source(self, source: Source) -> Source:
        self.conn.execute(
            "INSERT OR REPLACE INTO sources (id, sha256, kind, text, origin, timings_json, messages_json) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (source.id, source.sha256, source.kind, source.text, source.origin,
             json.dumps([t.model_dump() for t in source.timings]), json.dumps([m.model_dump() for m in source.messages])),
        )
        self.conn.commit()
        return source

    def get_source(self, source_id: str) -> Optional[Source]:
        r = self.conn.execute("SELECT * FROM sources WHERE id = ?", (source_id,)).fetchone()
        if r is None:
            return None
        return Source(
            id=r["id"], sha256=r["sha256"], kind=r["kind"], text=r["text"], origin=r["origin"],
            timings=[WordTiming(**t) for t in json.loads(r["timings_json"] or "[]")],
            messages=[MessageItem(**m) for m in json.loads(r["messages_json"] or "[]")],
        )

    def cut_quote(self, source_id: str, proposed_text: str, *, near_floor: float = 0.75) -> CheckResult:
        src = self.get_source(source_id)
        if src is None:
            raise KeyError(f"Unknown source: {source_id!r}")
        res = check_quote(src, proposed_text, near_floor=near_floor)
        for q in res.quotes:
            if src.text[q.start_char : q.end_char] != q.text:
                raise ValueError("Rule 1 violation: quote.text is not cut from source.text")
            self.conn.execute(
                """INSERT OR REPLACE INTO quotes
                   (id, source, start_char, end_char, text, before_text, after_text, start_sec, end_sec, message_id, match_kind, diff)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (q.id, q.source, q.start_char, q.end_char, q.text, q.before, q.after, q.start_sec, q.end_sec, q.message_id, q.match_kind, q.diff),
            )
        if res.quotes:
            self.conn.commit()
        return res

    def cut_sentence_numbers(self, source_id: str, sentences: list[str], numbers: list[int]) -> list[Quote]:
        quotes: list[Quote] = []
        for num in numbers:
            if 1 <= num <= len(sentences):
                quotes.extend(self.cut_quote(source_id, sentences[num - 1]).quotes)
        return quotes

    def get_quote(self, quote_id: str) -> Optional[Quote]:
        r = self.conn.execute("SELECT * FROM quotes WHERE id = ?", (quote_id,)).fetchone()
        if r is None:
            return None
        return Quote(
            id=r["id"], source=r["source"], start_char=r["start_char"], end_char=r["end_char"], text=r["text"],
            before=r["before_text"], after=r["after_text"], start_sec=r["start_sec"], end_sec=r["end_sec"],
            message_id=r["message_id"], match_kind=r["match_kind"], diff=r["diff"],
        )

    def add_claim(self, claim: Claim) -> Claim:
        for qid in claim.quotes:
            if self.get_quote(qid) is None:
                raise KeyError(f"Claim references unknown quote {qid!r}")
        for cid in claim.cites:
            if self.get_claim(cid) is None:
                raise KeyError(f"Summary claim cites unknown claim {cid!r}")
        self.conn.execute(
            """INSERT OR REPLACE INTO claims
               (id, label, polarity, quotes_json, wording, cites_json, unanticipated, confidence, reason, judge, made_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (claim.id, claim.label, claim.polarity, json.dumps(claim.quotes), claim.wording,
             json.dumps(claim.cites), int(claim.unanticipated), claim.confidence, claim.reason, claim.judge, claim.made_at),
        )
        self.conn.commit()
        return claim

    def add_speaker_claim(
        self, quote_id: str, speaker_value: str, *, label: str = "speaker.role",
        confidence: float = 0.7, judge: str = "diarizer", reason: str = "",
    ) -> Claim:
        return self.add_claim(
            Claim(label=label, polarity="affirms", quotes=[quote_id], wording=speaker_value,
                  confidence=confidence, reason=reason, judge=judge)
        )

    def run_judge(self, source_or_claim: object, frame: Frame, judge_fn: JudgeFn) -> list[Claim]:
        if not isinstance(source_or_claim, Source):
            raise TypeError("Rule 6 violation: judges may only read a Source, never a summary or Claim.")
        if self.get_source(source_or_claim.id) is None:
            self.add_source(source_or_claim)
        allowed = set(frame.label_names)
        sentences = [s.strip() for s in source_or_claim.text.splitlines() if s.strip()]
        saved: list[Claim] = []
        for prop in judge_fn(source_or_claim, frame):
            if allowed and not prop.unanticipated and prop.label not in allowed:
                continue
            cut_ids = [q.id for q in self.cut_sentence_numbers(source_or_claim.id, sentences, prop.sentence_numbers)]
            for p_txt in prop.proposed_quotes:
                cut_ids.extend(q.id for q in self.cut_quote(source_or_claim.id, p_txt).quotes)
            if cut_ids:
                saved.append(self.add_claim(Claim(
                    label=prop.label, polarity=prop.polarity, quotes=list(dict.fromkeys(cut_ids)),
                    wording=prop.wording, unanticipated=prop.unanticipated,
                    confidence=prop.confidence, reason=prop.reason, judge=prop.judge,
                )))
        return saved

    def get_claim(self, claim_id: str) -> Optional[Claim]:
        r = self.conn.execute("SELECT * FROM claims WHERE id = ?", (claim_id,)).fetchone()
        if r is None:
            return None
        return Claim(
            id=r["id"], label=r["label"], polarity=r["polarity"], quotes=json.loads(r["quotes_json"] or "[]"),
            wording=r["wording"], cites=json.loads(r["cites_json"] or "[]"),
            unanticipated=bool(r["unanticipated"]), confidence=r["confidence"],
            reason=r["reason"], judge=r["judge"], made_at=r["made_at"],
        )

    def review(self, claim_id: str, who: str, role: str, decision: str, corrected_value: Optional[str] = None) -> Review:
        if self.get_claim(claim_id) is None:
            raise KeyError(f"Unknown claim: {claim_id!r}")
        norm_dec = normalize_decision(decision)
        if norm_dec == "corrected" and not (corrected_value and corrected_value.strip()):
            raise ValueError("A 'corrected' review requires a non-empty corrected_value.")
        rev = Review(claim=claim_id, who=who, role=role, decision=norm_dec, corrected_value=corrected_value.strip() if corrected_value else None)
        self.conn.execute(
            "INSERT INTO reviews (id, claim, who, role, decision, corrected_value, made_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (rev.id, rev.claim, rev.who, rev.role, rev.decision, rev.corrected_value, rev.when),
        )
        self.conn.commit()
        return rev

    def list_reviews(self, claim_id: str) -> list[Review]:
        rows = self.conn.execute("SELECT * FROM reviews WHERE claim = ? ORDER BY seq ASC", (claim_id,)).fetchall()
        return [Review(id=r["id"], claim=r["claim"], who=r["who"], role=r["role"], decision=r["decision"],
                       corrected_value=r["corrected_value"], when=r["made_at"]) for r in rows]

    def set_use(self, claim_id: str, scope: UseScope, who: str) -> Use:
        """Promote or restrict a claim's use scope. Non-private scopes require an active, non-stale review."""
        resolved = self.resolve_claim(claim_id)
        if scope != "private":
            if resolved.state not in ("confirmed", "corrected"):
                raise ValueError(
                    f"Cannot set scope={scope!r} on claim {claim_id!r} in state={resolved.state!r}: "
                    "only confirmed or corrected claims may leave private draft scope."
                )
            if resolved.stale:
                raise ValueError(f"Cannot set scope={scope!r} on stale claim {claim_id!r}: re-confirm after upstream change.")
            if resolved.claim.is_assumed:
                raise ValueError(f"Cannot set scope={scope!r} on assumed claim {claim_id!r} without quote/citation provenance.")
        u = Use(claim=claim_id, scope=scope, who=who)
        self.conn.execute("INSERT INTO uses (id, claim, scope, who, made_at, withdrawn_at) VALUES (?, ?, ?, ?, ?, NULL)",
                          (u.id, u.claim, u.scope, u.who, u.when))
        self.conn.commit()
        return u

    def withdraw_use(self, claim_id: str, who: str) -> Use:
        now = utc_now_iso()
        u = Use(claim=claim_id, scope="private", who=who, when=now, withdrawn_when=now)
        self.conn.execute("INSERT INTO uses (id, claim, scope, who, made_at, withdrawn_at) VALUES (?, ?, 'private', ?, ?, ?)",
                          (u.id, u.claim, who, now, now))
        self.conn.commit()
        return u

    def resolve_claim(self, claim_id: str) -> StandingClaim:
        claim = self.get_claim(claim_id)
        if claim is None:
            raise KeyError(f"Unknown claim: {claim_id!r}")
        revs = self.list_reviews(claim.id)
        latest = revs[-1] if revs else None
        state: ClaimState = latest.decision if latest else ("assumed" if claim.is_assumed else "guessed")
        standing_wording, standing_label = claim.wording, claim.label
        if latest and latest.decision in ("corrected", "wrong_goal") and latest.corrected_value:
            if claim.wording:
                standing_wording = latest.corrected_value
            else:
                standing_label = latest.corrected_value

        use_row = self.conn.execute("SELECT * FROM uses WHERE claim = ? ORDER BY seq DESC LIMIT 1", (claim.id,)).fetchone()
        use_scope: UseScope = use_row["scope"] if use_row else "private"
        withdrawn = bool(use_row and use_row["withdrawn_at"])

        stale = False
        for cited_id in claim.cites:
            cited = self.resolve_claim(cited_id)
            if cited.state in ("not_true", "wrong_goal", "guessed", "assumed") or cited.withdrawn or cited.stale:
                stale = True
                break
            if cited.latest_review and cited.latest_review.decision == "corrected" and cited.latest_review.when >= claim.made_at:
                stale = True
                break

        quotes = [q for qid in claim.quotes if (q := self.get_quote(qid)) is not None]
        return StandingClaim(
            claim=claim, state=state, standing_wording=standing_wording, standing_label=standing_label,
            latest_review=latest, stale=stale, use_scope=use_scope, withdrawn=withdrawn, resolved_quotes=quotes,
        )

    def list_claims(
        self,
        *,
        label_prefix: str = "",
        quote_id: str = "",
        include_guessed: bool = False,
        include_stale: bool = False,
    ) -> list[StandingClaim]:
        """Return active reviewed, non-stale claims by default.

        Pass `include_guessed=True` for review/research views, or `include_stale=True` to inspect
        downstream summaries/plans invalidated by a later correction or withdrawal.
        """
        rows = self.conn.execute("SELECT id FROM claims ORDER BY rowid ASC").fetchall()
        out: list[StandingClaim] = []
        for r in rows:
            sc = self.resolve_claim(r["id"])
            if sc.state in ("not_true", "assumed", "wrong_goal") or sc.withdrawn:
                continue
            if not include_guessed and sc.state == "guessed":
                continue
            if not include_stale and sc.stale:
                continue
            if (label_prefix and not sc.standing_label.startswith(label_prefix)) or (quote_id and quote_id not in sc.claim.quotes):
                continue
            out.append(sc)
        return out

    what_stands = list_claims

    def stale_claims(self) -> list[StandingClaim]:
        """Return derived claims/plans whose cited evidence was corrected, rejected, or withdrawn."""
        rows = self.conn.execute("SELECT id FROM claims ORDER BY rowid ASC").fetchall()
        return [sc for r in rows if (sc := self.resolve_claim(r["id"])).stale and not sc.withdrawn]

    def pending_reviews(self, *, near_only: bool = False) -> list[StandingClaim]:
        rows = self.conn.execute("SELECT id FROM claims ORDER BY rowid ASC").fetchall()
        waiting: list[StandingClaim] = []
        for r in rows:
            sc = self.resolve_claim(r["id"])
            if sc.state == "guessed" and (not near_only or any(q.match_kind == "near" for q in sc.resolved_quotes)):
                waiting.append(sc)
        return waiting

    def counts_by_label(self, *, confirmed_only: bool = False, include_speakers: bool = False) -> dict[str, int]:
        counts: dict[str, int] = {}
        for sc in self.list_claims(include_guessed=not confirmed_only):
            if not sc.resolved_quotes or (not include_speakers and sc.standing_label.startswith("speaker.")):
                continue
            counts[sc.standing_label] = counts.get(sc.standing_label, 0) + 1
        return counts

    def speaker_for_quote(self, quote_id: str) -> Optional[StandingClaim]:
        matches = self.list_claims(label_prefix="speaker.", quote_id=quote_id, include_guessed=True)
        return matches[-1] if matches else None

    def export_review_sheet(self, csv_path: str | pathlib.Path, *, near_only: bool = False) -> int:
        out_rows = []
        for sc in self.pending_reviews(near_only=near_only):
            if sc.claim.label.startswith("speaker."):
                continue
            q = sc.resolved_quotes[0] if sc.resolved_quotes else None
            spk = self.speaker_for_quote(q.id) if q else None
            out_rows.append({
                "claim_id": sc.claim.id, "state": sc.state, "match_kind": q.match_kind if q else "",
                "label": sc.standing_label, "polarity": sc.claim.polarity, "wording": sc.standing_wording,
                "confidence": sc.claim.confidence, "source_id": q.source if q else "",
                "start_sec": q.start_sec if (q and q.start_sec is not None) else "",
                "end_sec": q.end_sec if (q and q.end_sec is not None) else "",
                "quote_text": " | ".join(rq.text for rq in sc.resolved_quotes),
                "diff": " | ".join(rq.diff for rq in sc.resolved_quotes if rq.diff),
                "speaker_standing": spk.standing_wording if spk else "", "decision": "", "corrected_value": "",
            })
        p = pathlib.Path(csv_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=REVIEW_SHEET_FIELDS)
            writer.writeheader()
            writer.writerows(out_rows)
        return len(out_rows)

    def import_review_sheet(self, csv_path: str | pathlib.Path, *, who: str, role: str) -> int:
        applied = 0
        with pathlib.Path(csv_path).open(newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                raw_dec = (row.get("decision") or "").strip()
                if raw_dec:
                    corr = (row.get("corrected_value") or "").strip() or None
                    self.review(row["claim_id"], who=who, role=role, decision=raw_dec, corrected_value=corr)
                    applied += 1
        return applied
