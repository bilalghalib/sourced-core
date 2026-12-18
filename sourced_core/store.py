"""SQLite store enforcing all six rules, add-only reviews, stale-on-read summaries, and review-gated uses."""

from __future__ import annotations

import contextlib
import csv
import json
import pathlib
import sqlite3
from datetime import datetime, timezone
from typing import Callable, Optional

from .check import CheckResult, check_quote, reanchor_quote
from .models import (
    AloudMirror,
    Claim,
    ClaimState,
    Encounter,
    MessageItem,
    ProposedClaim,
    Quote,
    Review,
    Source,
    StandingClaim,
    StandingEncounter,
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
CREATE TABLE IF NOT EXISTS encounters (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT UNIQUE NOT NULL, who TEXT NOT NULL, app TEXT NOT NULL,
    thing TEXT NOT NULL, thing_is TEXT NOT NULL CHECK (thing_is IN ('source', 'representation')),
    maker TEXT NOT NULL DEFAULT '', beside TEXT NOT NULL DEFAULT '', axis TEXT NOT NULL DEFAULT '',
    axis_author TEXT NOT NULL DEFAULT '', act TEXT NOT NULL, made_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_quotes_source ON quotes(source);
CREATE INDEX IF NOT EXISTS idx_claims_label ON claims(label);
CREATE INDEX IF NOT EXISTS idx_reviews_claim ON reviews(claim, seq);
CREATE INDEX IF NOT EXISTS idx_uses_claim ON uses(claim, seq);
CREATE INDEX IF NOT EXISTS idx_encounters_who_thing ON encounters(who, thing, thing_is, seq);
"""

# The two rules the record rests on, held by the file itself and not only by this library's methods:
# a review is never edited or removed, and a claim someone has reviewed is never rewritten. They stop
# accidents and honest bugs in any tool that opens the file. They are not a lock: whoever can open the
# file can still drop them.
RULES_SQL = """
CREATE TRIGGER IF NOT EXISTS reviews_are_add_only_update BEFORE UPDATE ON reviews
BEGIN SELECT RAISE(ABORT, 'Reviews are add-only: record a new review instead of editing one.'); END;
CREATE TRIGGER IF NOT EXISTS reviews_are_add_only_delete BEFORE DELETE ON reviews
BEGIN SELECT RAISE(ABORT, 'Reviews are add-only: a review cannot be removed.'); END;
CREATE TRIGGER IF NOT EXISTS reviewed_claim_is_frozen_update BEFORE UPDATE ON claims
WHEN EXISTS (SELECT 1 FROM reviews WHERE claim = OLD.id)
BEGIN SELECT RAISE(ABORT, 'A reviewed claim cannot be rewritten.'); END;
CREATE TRIGGER IF NOT EXISTS reviewed_claim_is_frozen_delete BEFORE DELETE ON claims
WHEN EXISTS (SELECT 1 FROM reviews WHERE claim = OLD.id)
BEGIN SELECT RAISE(ABORT, 'A reviewed claim cannot be removed.'); END;
"""

RECORD_FORMAT = "sourced-record"
RECORD_VERSION = 1

REVIEW_SHEET_FIELDS = [
    "claim_id", "state", "match_kind", "label", "polarity", "wording", "confidence",
    "source_id", "start_sec", "end_sec", "quote_text", "diff", "speaker_standing", "decision", "corrected_value",
]


def _plain_cell(value: object) -> object:
    """A spreadsheet runs a cell that starts with = + - or @ as a formula. A leading apostrophe makes it text."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def _check_review_words(norm_dec: str, corrected_value: Optional[str]) -> None:
    if norm_dec == "corrected" and not (corrected_value and corrected_value.strip()):
        raise ValueError("A 'corrected' review requires a non-empty corrected_value.")
    if norm_dec == "confirmed" and corrected_value and corrected_value.strip():
        # Saving both would keep the guess standing and quietly drop the person's own words.
        raise ValueError(
            "A 'confirmed' review cannot carry a corrected_value. Use decision='corrected' to put those "
            "words in place of the guess, or leave corrected_value empty to confirm it as it stands."
        )


class Store:
    """One SQLite file per project."""

    def __init__(self, path: str | pathlib.Path, *, device: str = "") -> None:
        self.path = pathlib.Path(path)
        self._in_write = False
        self.device = device  # stamped on reviews so records from two devices can be merged later
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path), timeout=15.0)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON;")
        self.conn.executescript(SCHEMA_SQL)
        # Migrate existing 0.1.0 DBs lacking `unanticipated` column gracefully
        cols = {r[1] for r in self.conn.execute("PRAGMA table_info(claims)").fetchall()}
        if "unanticipated" not in cols:
            self.conn.execute("ALTER TABLE claims ADD COLUMN unanticipated INTEGER NOT NULL DEFAULT 0")
        if "device" not in {r[1] for r in self.conn.execute("PRAGMA table_info(reviews)").fetchall()}:
            self.conn.execute("ALTER TABLE reviews ADD COLUMN device TEXT NOT NULL DEFAULT ''")
        if "saved_by" not in {r[1] for r in self.conn.execute("PRAGMA table_info(sources)").fetchall()}:
            # Which app saved a source through the server ('' when a trusted local tool did).
            self.conn.execute("ALTER TABLE sources ADD COLUMN saved_by TEXT NOT NULL DEFAULT ''")
        if "after_review_seq" not in {r[1] for r in self.conn.execute("PRAGMA table_info(uses)").fetchall()}:
            self.conn.execute("ALTER TABLE uses ADD COLUMN after_review_seq INTEGER")
        if "after_review_seq" not in cols:
            # The store's own clock: how many reviews the record held when this claim was saved. A claim's
            # `made_at` comes from whoever wrote it, so it cannot decide what the claim was built on.
            self.conn.execute("ALTER TABLE claims ADD COLUMN after_review_seq INTEGER")
        self.conn.executescript(RULES_SQL)
        self.conn.commit()

    @contextlib.contextmanager
    def _writing(self):
        """Hold the write lock from the first check to the last write, so nothing lands in between."""
        if self._in_write:
            yield
            return
        self.conn.execute("BEGIN IMMEDIATE")
        self._in_write = True
        try:
            yield
        except BaseException:
            self.conn.rollback()
            raise
        else:
            self.conn.commit()
        finally:
            self._in_write = False

    def close(self) -> None:
        self.conn.close()

    def source_saved_by(self, source_id: str) -> Optional[str]:
        """The app that first saved this source through the server, '' for a trusted local tool, None if unknown."""
        r = self.conn.execute("SELECT saved_by FROM sources WHERE id = ?", (source_id,)).fetchone()
        return None if r is None else r["saved_by"]

    def add_source(self, source: Source, *, saved_by: str = "") -> Source:
        """Save a source. Saving changed text under an existing id is a new revision of that source.

        Quotes already cut from it are re-anchored when their exact words are still there. A quote whose
        words are gone keeps its record of what was said, and every claim resting on it reads as stale.
        """
        with self._writing():
            old = self.conn.execute("SELECT sha256 FROM sources WHERE id = ?", (source.id,)).fetchone()
            if old is not None and old["sha256"] == source.sha256:
                # The same words saved again. Keep what is already known about them (who said which part,
                # when each word was spoken, where it came from) unless this save brings its own.
                kept = self.get_source(source.id)
                source = source.model_copy(update={
                    "timings": source.timings or kept.timings,
                    "messages": source.messages or kept.messages,
                    "origin": source.origin or kept.origin,
                })
            if old is not None and old["sha256"] != source.sha256:
                for r in self.conn.execute("SELECT id FROM quotes WHERE source = ?", (source.id,)).fetchall():
                    q = self.get_quote(r["id"])
                    moved = reanchor_quote(q, source) if q.text in source.text else None
                    if moved is not None:
                        self.conn.execute(
                            "UPDATE quotes SET start_char = ?, end_char = ?, before_text = ?, after_text = ?, "
                            "start_sec = ?, end_sec = ?, message_id = ? WHERE id = ?",
                            (moved.start_char, moved.end_char, moved.before, moved.after,
                             moved.start_sec, moved.end_sec, moved.message_id, q.id),
                        )
            self.conn.execute(
                "INSERT OR REPLACE INTO sources (id, sha256, kind, text, origin, timings_json, messages_json, saved_by) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, COALESCE((SELECT saved_by FROM sources WHERE id = ?), ?))",
                (source.id, source.sha256, source.kind, source.text, source.origin,
                 json.dumps([t.model_dump() for t in source.timings]), json.dumps([m.model_dump() for m in source.messages]),
                 source.id, saved_by),
            )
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

    def quote_in_source(self, quote: Quote) -> bool:
        """Rule 1 at read time: the quote's words still sit at its place in the stored source."""
        r = self.conn.execute(
            "SELECT substr(text, ?, ?) = ? FROM sources WHERE id = ?",
            (quote.start_char + 1, quote.end_char - quote.start_char, quote.text, quote.source),
        ).fetchone()
        if r and r[0]:
            return True
        if r is None:
            return False
        # SQLite's substr stops at a NUL character, so check the slow way before calling a quote lost.
        row = self.conn.execute("SELECT text FROM sources WHERE id = ? AND instr(CAST(text AS BLOB), x'00') > 0", (quote.source,)).fetchone()
        return bool(row) and row["text"][quote.start_char : quote.end_char] == quote.text

    def _rests_on(self, start_ids: list[str], target: str) -> bool:
        """True when any claim in `start_ids` cites `target`, directly or through other claims."""
        seen: set[str] = set()
        todo = list(start_ids)
        while todo:
            cid = todo.pop()
            if cid == target:
                return True
            if cid in seen:
                continue
            seen.add(cid)
            row = self.conn.execute("SELECT cites_json FROM claims WHERE id = ?", (cid,)).fetchone()
            if row is not None:
                todo.extend(json.loads(row["cites_json"] or "[]"))
        return False

    def add_claim(self, claim: Claim) -> Claim:
        with self._writing():
            for qid in claim.quotes:
                if self.get_quote(qid) is None:
                    raise KeyError(f"Claim references unknown quote {qid!r}")
            for cid in claim.cites:
                if self.get_claim(cid) is None:
                    raise KeyError(f"Summary claim cites unknown claim {cid!r}")
            if self._rests_on(claim.cites, claim.id):
                raise ValueError(f"Claim {claim.id!r} cannot cite itself, directly or through the claims it cites.")
            existing = self.get_claim(claim.id)
            if existing is not None and self.list_reviews(claim.id):
                # A reviewed claim is frozen: the person's answer was about these exact words.
                if existing.model_dump(exclude={"made_at"}) == claim.model_dump(exclude={"made_at"}):
                    return existing
                raise ValueError(
                    f"Claim {claim.id!r} has been reviewed and cannot be rewritten. "
                    "Record a correction, or add a new claim under a new id."
                )
            self.conn.execute(
                """INSERT INTO claims
                   (id, label, polarity, quotes_json, wording, cites_json, unanticipated, confidence, reason, judge, made_at, after_review_seq)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, (SELECT COALESCE(MAX(seq), 0) FROM reviews))
                   ON CONFLICT(id) DO UPDATE SET
                     label = excluded.label, polarity = excluded.polarity, quotes_json = excluded.quotes_json,
                     wording = excluded.wording, cites_json = excluded.cites_json, unanticipated = excluded.unanticipated,
                     confidence = excluded.confidence, reason = excluded.reason, judge = excluded.judge,
                     made_at = excluded.made_at, after_review_seq = excluded.after_review_seq""",
                (claim.id, claim.label, claim.polarity, json.dumps(claim.quotes), claim.wording,
                 json.dumps(claim.cites), int(claim.unanticipated), claim.confidence, claim.reason, claim.judge, claim.made_at),
            )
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
        _check_review_words(norm_dec, corrected_value)
        rev = Review(claim=claim_id, who=who, role=role, decision=norm_dec,
                     corrected_value=corrected_value.strip() if corrected_value else None, device=self.device)
        self.conn.execute(
            "INSERT INTO reviews (id, claim, who, role, decision, corrected_value, made_at, device) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (rev.id, rev.claim, rev.who, rev.role, rev.decision, rev.corrected_value, rev.when, rev.device),
        )
        if not self._in_write:
            self.conn.commit()
        return rev

    def list_reviews(self, claim_id: str) -> list[Review]:
        rows = self.conn.execute("SELECT * FROM reviews WHERE claim = ? ORDER BY seq ASC", (claim_id,)).fetchall()
        return [Review(id=r["id"], claim=r["claim"], who=r["who"], role=r["role"], decision=r["decision"],
                       corrected_value=r["corrected_value"], when=r["made_at"], device=r["device"]) for r in rows]

    def set_use(self, claim_id: str, scope: UseScope, who: str) -> Use:
        """Promote or restrict a claim's use scope. Non-private scopes require an active, non-stale review."""
        resolved = self.resolve_claim(claim_id)
        if resolved.withdrawn:
            raise ValueError(
                f"Claim {claim_id!r} was withdrawn. It stays withdrawn until the person reviews it again."
            )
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
        self.conn.execute(
            "INSERT INTO uses (id, claim, scope, who, made_at, withdrawn_at, after_review_seq) "
            "VALUES (?, ?, 'private', ?, ?, ?, (SELECT COALESCE(MAX(seq), 0) FROM reviews))",
            (u.id, u.claim, who, now, now))
        self.conn.commit()
        return u

    def _last_rewording(self, claim_id: str) -> Optional[sqlite3.Row]:
        """The most recent review that changed what the claim says (a correction, or a redirect with words)."""
        return self.conn.execute(
            "SELECT seq, corrected_value, made_at FROM reviews WHERE claim = ? AND decision IN ('corrected', 'wrong_goal') "
            "AND corrected_value IS NOT NULL AND corrected_value != '' ORDER BY seq DESC LIMIT 1", (claim_id,),
        ).fetchone()

    def resolve_claim(self, claim_id: str, *, _memo: Optional[dict[str, StandingClaim]] = None,
                      _path: tuple[str, ...] = ()) -> StandingClaim:
        memo = _memo if _memo is not None else {}
        if claim_id in memo:
            return memo[claim_id]
        claim = self.get_claim(claim_id)
        if claim is None:
            raise KeyError(f"Unknown claim: {claim_id!r}")
        revs = self.list_reviews(claim.id)
        latest = revs[-1] if revs else None
        state: ClaimState = latest.decision if latest else ("assumed" if claim.is_assumed else "guessed")
        standing_wording, standing_label = claim.wording, claim.label
        # A correction stays in force until another one replaces it. A later "confirmed" is a yes to the
        # words that stand now, which are the corrected ones: that is all the person was shown.
        reworded = self._last_rewording(claim.id)
        if reworded is not None:
            if claim.wording:
                standing_wording = reworded["corrected_value"]
            else:
                standing_label = reworded["corrected_value"]

        use_row = self.conn.execute("SELECT * FROM uses WHERE claim = ? ORDER BY seq DESC LIMIT 1", (claim.id,)).fetchone()
        use_scope: UseScope = use_row["scope"] if use_row else "private"
        withdrawn = bool(use_row and use_row["withdrawn_at"])
        if withdrawn:
            # A withdrawal holds until the person says yes again (Bilal, 10 Dec 2026). No one else can undo it.
            if use_row["after_review_seq"] is not None:
                again = self.conn.execute(
                    "SELECT 1 FROM reviews WHERE claim = ? AND decision IN ('confirmed', 'corrected') AND seq > ? LIMIT 1",
                    (claim.id, use_row["after_review_seq"]),
                ).fetchone()
            else:  # withdrawn by an earlier version: compare the two clocks as times
                gone_at = self._parse_iso(use_row["withdrawn_at"])
                again = next((r for r in revs if r.decision in ("confirmed", "corrected")
                              and gone_at and (t := self._parse_iso(r.when)) and t > gone_at), None)
            withdrawn = again is None

        saved_after = self.conn.execute("SELECT after_review_seq FROM claims WHERE id = ?", (claim.id,)).fetchone()[0]
        stale = False
        for cited_id in claim.cites:
            if cited_id == claim_id or cited_id in _path:
                stale = True  # a claim that rests on itself rests on nothing
                break
            cited = self.resolve_claim(cited_id, _memo=memo, _path=_path + (claim_id,))
            if cited.state in ("not_true", "wrong_goal", "guessed", "assumed") or cited.withdrawn or cited.stale:
                stale = True
                break
            changed = self._last_rewording(cited_id)
            if changed is not None:
                if saved_after is not None:
                    reworded_later = changed["seq"] > saved_after
                else:  # a claim saved by an earlier version: compare the two clocks as times, not as text
                    a, b = self._parse_iso(changed["made_at"]), self._parse_iso(claim.made_at)
                    reworded_later = (a >= b) if (a and b) else (changed["made_at"] >= claim.made_at)
                if reworded_later:
                    stale = True
                    break

        quotes = [q for qid in claim.quotes if (q := self.get_quote(qid)) is not None]
        if not all(self.quote_in_source(q) for q in quotes):
            stale = True  # the source was re-imported and no longer holds these words
        out = StandingClaim(
            claim=claim, state=state, standing_wording=standing_wording, standing_label=standing_label,
            latest_review=latest, stale=stale, use_scope=use_scope, withdrawn=withdrawn, resolved_quotes=quotes,
        )
        memo[claim_id] = out
        return out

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
        memo: dict[str, StandingClaim] = {}
        for r in rows:
            sc = self.resolve_claim(r["id"], _memo=memo)
            if sc.state in ("not_true", "assumed") or sc.withdrawn:
                continue
            if sc.state == "wrong_goal" and not (sc.latest_review and sc.latest_review.corrected_value):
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
        """Return claims whose cited evidence was corrected, rejected, or withdrawn, or whose quote left its source."""
        rows = self.conn.execute("SELECT id FROM claims ORDER BY rowid ASC").fetchall()
        memo: dict[str, StandingClaim] = {}
        return [sc for r in rows if (sc := self.resolve_claim(r["id"], _memo=memo)).stale and not sc.withdrawn]

    def pending_reviews(self, *, near_only: bool = False) -> list[StandingClaim]:
        rows = self.conn.execute("SELECT id FROM claims ORDER BY rowid ASC").fetchall()
        waiting: list[StandingClaim] = []
        memo: dict[str, StandingClaim] = {}
        for r in rows:
            sc = self.resolve_claim(r["id"], _memo=memo)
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
        # Written for Excel, where reviewers open it (Bilal, 13 Dec 2026): the byte-order mark makes Excel
        # read Arabic as Arabic, and a cell that would run as a formula is turned into plain text.
        with p.open("w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=REVIEW_SHEET_FIELDS)
            writer.writeheader()
            writer.writerows({k: _plain_cell(v) for k, v in row.items()} for row in out_rows)
        return len(out_rows)

    def import_review_sheet(self, csv_path: str | pathlib.Path, *, who: str, role: str) -> int:
        """Apply the decisions a reviewer filled in. All of the sheet is applied, or none of it.

        Reads sheets saved by Excel as they come: with a byte-order mark, and with `;` or a tab between
        cells where the computer's language uses the comma for decimals. A row with words in
        `corrected_value` and no decision is a correction. A row that both confirms and corrects is
        refused, because only one of the two can stand.
        """
        raw = pathlib.Path(csv_path).read_text(encoding="utf-8-sig")
        header = raw.split("\n", 1)[0]
        delimiter = max(",;\t", key=header.count)
        todo: list[tuple[str, str, Optional[str]]] = []
        problems: list[str] = []
        reader = csv.DictReader(raw.splitlines(keepends=True), delimiter=delimiter)
        if "claim_id" not in (reader.fieldnames or []) or "decision" not in (reader.fieldnames or []):
            raise ValueError("The review sheet needs 'claim_id' and 'decision' columns in its first row.")
        for line_no, row in enumerate(reader, start=2):
            raw_dec = (row.get("decision") or "").strip()
            corr = (row.get("corrected_value") or "").strip() or None
            claim_id = (row.get("claim_id") or "").strip()
            if claim_id.startswith("'") and self.get_claim(claim_id) is None:
                claim_id = claim_id[1:]  # the guard this library puts on a cell that looks like a formula
            if not raw_dec and not corr:
                continue
            try:
                decision = normalize_decision(raw_dec) if raw_dec else "corrected"
            except ValueError as exc:
                problems.append(f"row {line_no}: {exc}")
                continue
            if self.get_claim(claim_id) is None:
                problems.append(f"row {line_no}: no claim {claim_id!r} in this record")
            elif decision == "corrected" and not corr:
                problems.append(f"row {line_no}: 'corrected' needs the corrected words in corrected_value")
            elif decision == "confirmed" and corr:
                problems.append(f"row {line_no}: says 'confirmed' and also gives corrected words; keep one")
            else:
                todo.append((claim_id, decision, corr))
        if problems:
            raise ValueError("Nothing was imported. Fix these rows and import again: " + "; ".join(problems))
        with self._writing():
            for claim_id, decision, corr in todo:
                self.review(claim_id, who=who, role=role, decision=decision, corrected_value=corr)
        return len(todo)

    # ── Encounter Protocol (Draft 0: met is not known; source != representation; first sight fades) ──

    @staticmethod
    def _parse_iso(ts_str: str) -> Optional[datetime]:
        if not ts_str:
            return None
        try:
            dt = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
            return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            return None

    def add_encounter(self, encounter: Encounter) -> StandingEncounter:
        """Record an encounter pointer and act. Never creates or confirms a Claim."""
        self.conn.execute(
            """INSERT INTO encounters
               (id, who, app, thing, thing_is, maker, beside, axis, axis_author, act, made_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                encounter.id, encounter.who, encounter.app, encounter.thing, encounter.thing_is,
                encounter.maker, encounter.beside, encounter.axis, encounter.axis_author,
                encounter.act, encounter.when,
            ),
        )
        self.conn.commit()
        resolved = self.list_encounters(
            who=encounter.who, thing=encounter.thing, thing_is=encounter.thing_is, include_faded=True
        )
        return next((se for se in resolved if se.encounter.id == encounter.id), resolved[-1])

    def list_encounters(
        self,
        *,
        who: str = "",
        thing: str = "",
        thing_is: str = "",
        include_faded: bool = False,
        fade_after_days: float = 30.0,
        now_iso: str = "",
        app: str = "",
    ) -> list[StandingEncounter]:
        """Resolve encounters with worked-out pass numbers, gaps, and first-sight fading.

        Source and representation encounters are tracked on strictly separate tracks so meeting
        a summary twice never merges with meeting the source itself.
        """
        clauses: list[str] = []
        params: list[object] = []
        if who:
            clauses.append("who = ?")
            params.append(who)
        if thing:
            clauses.append("thing = ?")
            params.append(thing)
        if thing_is:
            clauses.append("thing_is = ?")
            params.append(thing_is)
        if app:
            clauses.append("app = ?")
            params.append(app)
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self.conn.execute(
            f"SELECT * FROM encounters {where_sql} ORDER BY made_at ASC, seq ASC",
            tuple(params),
        ).fetchall()

        now_dt = self._parse_iso(now_iso) or datetime.now(timezone.utc)
        fade_sec = fade_after_days * 86400.0

        # Group strictly by (who, thing, thing_is) so source and representation never merge
        tracks: dict[tuple[str, str, str], list[Encounter]] = {}
        ordered_encs: list[Encounter] = []
        for r in rows:
            enc = Encounter(
                id=r["id"], who=r["who"], app=r["app"], thing=r["thing"], thing_is=r["thing_is"],
                maker=r["maker"], beside=r["beside"], axis=r["axis"], axis_author=r["axis_author"],
                act=r["act"], when=r["made_at"],
            )
            ordered_encs.append(enc)
            tracks.setdefault((enc.who, enc.thing, enc.thing_is), []).append(enc)

        by_id: dict[str, StandingEncounter] = {}
        for key, seq_list in tracks.items():
            total_passes = len(seq_list)
            prev_dt: Optional[datetime] = None
            for idx, enc in enumerate(seq_list, start=1):
                cur_dt = self._parse_iso(enc.when)
                gap = (cur_dt - prev_dt).total_seconds() if (cur_dt and prev_dt) else None
                if gap is not None and gap < 0:
                    gap = 0.0
                prev_dt = cur_dt or prev_dt
                is_faded = False
                if total_passes == 1 and fade_after_days > 0 and cur_dt is not None:
                    if (now_dt - cur_dt).total_seconds() > fade_sec:
                        is_faded = True
                by_id[enc.id] = StandingEncounter(
                    encounter=enc,
                    pass_number=idx,
                    is_first_sight=(idx == 1),
                    gap_seconds=gap,
                    faded=is_faded,
                )

        out: list[StandingEncounter] = []
        for enc in ordered_encs:
            se = by_id[enc.id]
            if not include_faded and se.faded:
                continue
            out.append(se)
        return out

    # ── One record, one file: the portable shape shared with the JavaScript library ──

    def export_record(self) -> dict:
        """The whole record as plain data (`sourced-record` version 1), ready for `json.dumps`.

        The JavaScript library (`js/`) reads and writes the same shape, so a record can move between a
        browser and this file. Character positions count whole characters (code points), as Python does.
        """
        def rows(sql: str) -> list[sqlite3.Row]:
            return self.conn.execute(sql).fetchall()

        return {
            "format": RECORD_FORMAT,
            "version": RECORD_VERSION,
            "exported_at": utc_now_iso(),
            "sources": [
                {"id": r["id"], "sha256": r["sha256"], "kind": r["kind"], "text": r["text"], "origin": r["origin"],
                 "timings": json.loads(r["timings_json"] or "[]"), "messages": json.loads(r["messages_json"] or "[]"),
                 "saved_by": r["saved_by"]}
                for r in rows("SELECT * FROM sources ORDER BY rowid ASC")
            ],
            "quotes": [
                {"id": r["id"], "source": r["source"], "start_char": r["start_char"], "end_char": r["end_char"],
                 "text": r["text"], "before": r["before_text"], "after": r["after_text"], "start_sec": r["start_sec"],
                 "end_sec": r["end_sec"], "message_id": r["message_id"], "match_kind": r["match_kind"], "diff": r["diff"]}
                for r in rows("SELECT * FROM quotes ORDER BY rowid ASC")
            ],
            "claims": [
                {"id": r["id"], "label": r["label"], "polarity": r["polarity"], "quotes": json.loads(r["quotes_json"] or "[]"),
                 "wording": r["wording"], "cites": json.loads(r["cites_json"] or "[]"), "unanticipated": bool(r["unanticipated"]),
                 "confidence": r["confidence"], "reason": r["reason"], "judge": r["judge"], "made_at": r["made_at"],
                 "after_review_seq": r["after_review_seq"]}
                for r in rows("SELECT * FROM claims ORDER BY rowid ASC")
            ],
            "reviews": [
                {"seq": r["seq"], "id": r["id"], "claim": r["claim"], "who": r["who"], "role": r["role"],
                 "decision": r["decision"], "corrected_value": r["corrected_value"], "when": r["made_at"], "device": r["device"]}
                for r in rows("SELECT * FROM reviews ORDER BY seq ASC")
            ],
            "uses": [
                {"seq": r["seq"], "id": r["id"], "claim": r["claim"], "scope": r["scope"], "who": r["who"],
                 "when": r["made_at"], "withdrawn_when": r["withdrawn_at"], "after_review_seq": r["after_review_seq"]}
                for r in rows("SELECT * FROM uses ORDER BY seq ASC")
            ],
            "encounters": [
                {"seq": r["seq"], "id": r["id"], "who": r["who"], "app": r["app"], "thing": r["thing"],
                 "thing_is": r["thing_is"], "maker": r["maker"], "beside": r["beside"], "axis": r["axis"],
                 "axis_author": r["axis_author"], "act": r["act"], "when": r["made_at"]}
                for r in rows("SELECT * FROM encounters ORDER BY seq ASC")
            ],
        }

    def import_record(self, data: dict) -> dict[str, int]:
        """Load an exported record into this store, which must be empty. All of it is loaded, or none.

        Every row is checked on the way in (a source's hash, a quote's source, a claim's quotes and cites,
        a review's claim and decision), so a hand-edited file cannot slip in a review of nothing. Merging
        two records that both hold reviews is a different job and is not done here.
        """
        if not isinstance(data, dict) or data.get("format") != RECORD_FORMAT:
            raise ValueError(f"Not a {RECORD_FORMAT} file.")
        if data.get("version") != RECORD_VERSION:
            raise ValueError(f"Unknown {RECORD_FORMAT} version {data.get('version')!r}; this library reads version {RECORD_VERSION}.")
        with self._writing():
            for table in ("sources", "quotes", "claims", "reviews", "uses", "encounters"):
                if self.conn.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone():
                    raise ValueError("import_record needs an empty record: this one already holds rows.")
            for s in data.get("sources", []):
                src = Source(id=s["id"], sha256=s.get("sha256", ""), kind=s.get("kind", "text"), text=s["text"],
                             origin=s.get("origin", ""), timings=[WordTiming(**t) for t in s.get("timings", [])],
                             messages=[MessageItem(**m) for m in s.get("messages", [])])
                self.conn.execute(
                    "INSERT INTO sources (id, sha256, kind, text, origin, timings_json, messages_json, saved_by) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (src.id, src.sha256, src.kind, src.text, src.origin, json.dumps([t.model_dump() for t in src.timings]),
                     json.dumps([m.model_dump() for m in src.messages]), s.get("saved_by", "")),
                )
            for q in data.get("quotes", []):
                quote = Quote(**q)
                if self.conn.execute("SELECT 1 FROM sources WHERE id = ?", (quote.source,)).fetchone() is None:
                    raise ValueError(f"Quote {quote.id!r} names unknown source {quote.source!r}.")
                self.conn.execute(
                    """INSERT INTO quotes (id, source, start_char, end_char, text, before_text, after_text, start_sec, end_sec, message_id, match_kind, diff)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (quote.id, quote.source, quote.start_char, quote.end_char, quote.text, quote.before, quote.after,
                     quote.start_sec, quote.end_sec, quote.message_id, quote.match_kind, quote.diff),
                )
            for c in data.get("claims", []):
                after = c.get("after_review_seq")
                claim = Claim(**{k: v for k, v in c.items() if k != "after_review_seq"})
                for qid in claim.quotes:
                    if self.get_quote(qid) is None:
                        raise ValueError(f"Claim {claim.id!r} names unknown quote {qid!r}.")
                self.conn.execute(
                    """INSERT INTO claims (id, label, polarity, quotes_json, wording, cites_json, unanticipated, confidence, reason, judge, made_at, after_review_seq)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (claim.id, claim.label, claim.polarity, json.dumps(claim.quotes), claim.wording, json.dumps(claim.cites),
                     int(claim.unanticipated), claim.confidence, claim.reason, claim.judge, claim.made_at,
                     after if isinstance(after, int) else None),
                )
            for c in data.get("claims", []):
                for cid in c.get("cites", []):
                    if self.get_claim(cid) is None:
                        raise ValueError(f"Claim {c['id']!r} cites unknown claim {cid!r}.")
            last_seq = 0
            for r in data.get("reviews", []):
                rev = Review(id=r["id"], claim=r["claim"], who=r["who"], role=r["role"], decision=r["decision"],
                             corrected_value=r.get("corrected_value"), when=r["when"], device=r.get("device", ""))
                _check_review_words(rev.decision, rev.corrected_value)
                if self.get_claim(rev.claim) is None:
                    raise ValueError(f"Review {rev.id!r} names unknown claim {rev.claim!r}.")
                seq = r.get("seq")
                if not isinstance(seq, int) or seq <= last_seq:
                    raise ValueError("Reviews must carry rising whole-number seq values.")
                last_seq = seq
                self.conn.execute(
                    "INSERT INTO reviews (seq, id, claim, who, role, decision, corrected_value, made_at, device) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (seq, rev.id, rev.claim, rev.who, rev.role, rev.decision, rev.corrected_value, rev.when, rev.device),
                )
            for u in data.get("uses", []):
                use = Use(id=u["id"], claim=u["claim"], scope=u["scope"], who=u["who"], when=u["when"], withdrawn_when=u.get("withdrawn_when"))
                target = self.get_claim(use.claim)
                if target is None:
                    raise ValueError(f"Use {use.id!r} names unknown claim {use.claim!r}.")
                if use.scope != "private" and not target.quotes and not target.cites:
                    raise ValueError(f"Use {use.id!r} would share a claim without a quote or citation.")
                after = u.get("after_review_seq")
                self.conn.execute(
                    "INSERT INTO uses (id, claim, scope, who, made_at, withdrawn_at, after_review_seq) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (use.id, use.claim, use.scope, use.who, use.when, use.withdrawn_when, after if isinstance(after, int) else None),
                )
            for e in data.get("encounters", []):
                enc = Encounter(**{k: v for k, v in e.items() if k != "seq"})
                self.conn.execute(
                    """INSERT INTO encounters (id, who, app, thing, thing_is, maker, beside, axis, axis_author, act, made_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (enc.id, enc.who, enc.app, enc.thing, enc.thing_is, enc.maker, enc.beside, enc.axis, enc.axis_author, enc.act, enc.when),
                )
        return {k: len(data.get(k, [])) for k in ("sources", "quotes", "claims", "reviews", "uses", "encounters")}

    # ── IRIS + Prompt 3: "Say it aloud" humble mirror ──

    def say_aloud(
        self,
        *,
        who: str = "",
        label_prefix: str = "",
        fade_after_days: float = 30.0,
        now_iso: str = "",
        encounters_from_app: str = "",
    ) -> AloudMirror:
        """Build a bounded, humble statement of confirmed claims, candidate questions, encounters, and stale plans."""
        confirmed_items: list[dict] = []
        question_items: list[dict] = []
        stale_items: list[dict] = []
        spoken: list[str] = []

        for sc in self.list_claims(label_prefix=label_prefix, include_guessed=False, include_stale=False):
            if sc.standing_label.startswith("speaker.") and not label_prefix.startswith("speaker."):
                continue
            q_txt = sc.resolved_quotes[0].text if sc.resolved_quotes else ""
            src_id = sc.resolved_quotes[0].source if sc.resolved_quotes else ""
            statement = sc.standing_wording or (
                f"not {sc.standing_label}" if sc.claim.polarity == "denies" else sc.standing_label)
            confirmed_items.append({
                "claim_id": sc.claim.id,
                "label": sc.standing_label,
                "polarity": sc.claim.polarity,
                "state": sc.state,
                "statement": statement,
                "quote": q_txt,
                "source_id": src_id,
            })
            if q_txt:
                spoken.append(f"Confirmed under {sc.standing_label}: {statement}. Based on your words: \"{q_txt}\".")
            else:
                spoken.append(f"Confirmed under {sc.standing_label}: {statement}.")

        for sc in self.pending_reviews():
            if sc.standing_label.startswith("speaker.") and not label_prefix.startswith("speaker."):
                continue
            if label_prefix and not sc.standing_label.startswith(label_prefix):
                continue
            q_txt = sc.resolved_quotes[0].text if sc.resolved_quotes else ""
            src_id = sc.resolved_quotes[0].source if sc.resolved_quotes else ""
            guess_text = sc.standing_wording or (
                f"not {sc.standing_label}" if sc.claim.polarity == "denies" else sc.standing_label)
            question = (
                f"I have an unconfirmed guess under {sc.standing_label}: \"{guess_text}\""
                + (f", drawn from \"{q_txt}\"" if q_txt else "")
                + ". Does that hold, or should I correct or drop it?"
            )
            question_items.append({
                "claim_id": sc.claim.id,
                "label": sc.standing_label,
                "polarity": sc.claim.polarity,
                "guess": guess_text,
                "quote": q_txt,
                "source_id": src_id,
                "question": question,
            })
            spoken.append(question)

        # Group non-faded encounters by (encounter.who, encounter.thing) keeping source vs representation distinct
        active_encs = self.list_encounters(who=who, include_faded=False, fade_after_days=fade_after_days,
                                           now_iso=now_iso, app=encounters_from_app)
        by_thing: dict[str, dict[str, list[StandingEncounter]]] = {}
        for se in active_encs:
            bucket = by_thing.setdefault(se.encounter.thing, {"source": [], "representation": []})
            bucket[se.encounter.thing_is].append(se)

        encounter_summaries: list[dict] = []
        for thing_ptr, tracks in by_thing.items():
            src_list = tracks["source"]
            rep_list = tracks["representation"]
            if rep_list and not src_list:
                note = (
                    f"You met {thing_ptr} {len(rep_list)} time"
                    f"{'' if len(rep_list) == 1 else 's'} as a re-presentation, and not yet in the source itself."
                )
            elif len(src_list) == 1 and not rep_list:
                last = src_list[0].encounter
                note = f"You met {thing_ptr} once at first sight ({last.act} in {last.app}) and have not returned yet."
            else:
                note = (
                    f"You returned to {thing_ptr}: {len(src_list)} source pass"
                    f"{'' if len(src_list) == 1 else 'es'}"
                    + (f" and {len(rep_list)} re-presentation pass{'es' if len(rep_list) != 1 else ''}." if rep_list else ".")
                )
            encounter_summaries.append({
                "thing": thing_ptr,
                "source_passes": len(src_list),
                "representation_passes": len(rep_list),
                "returned_to_source": len(src_list) >= 2,
                "summary": note,
            })
            spoken.append(note)

        for sc in self.stale_claims():
            if label_prefix and not sc.standing_label.startswith(label_prefix):
                continue
            st_text = sc.standing_wording or sc.standing_label
            stale_items.append({
                "claim_id": sc.claim.id,
                "label": sc.standing_label,
                "statement": st_text,
            })
            spoken.append(f"Retired stale plan under {sc.standing_label}: {st_text}.")

        if not spoken:
            spoken.append("Nothing is confirmed or waiting for your review yet.")

        return AloudMirror(
            who=who,
            confirmed=confirmed_items,
            questions=question_items,
            encounters=encounter_summaries,
            stale=stale_items,
            spoken_lines=spoken,
        )
