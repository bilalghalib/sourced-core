"""Core data records using the eight canonical words and clear states."""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timezone
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

SourceKind = Literal["text", "transcript", "chat"]
MatchKind = Literal["exact", "normalised", "near"]
MatchOutcome = Literal["exact", "normalised", "stitched", "near", "not_found"]
Polarity = Literal["affirms", "denies"]
Decision = Literal["confirmed", "corrected", "not_true", "wrong_goal"]
ClaimState = Literal["guessed", "confirmed", "corrected", "not_true", "wrong_goal", "assumed"]
UseScope = Literal["private", "project", "public"]
EncounterThingKind = Literal["source", "representation"]
EncounterAct = Literal[
    "opened", "heard", "read", "replayed", "slowed", "skipped",
    "stopped", "asked", "answered_check", "restated", "kept",
]

MATCH_OUTCOMES: tuple[str, ...] = ("exact", "normalised", "stitched", "near", "not_found")
POLARITIES: tuple[str, ...] = ("affirms", "denies")
DECISIONS: tuple[str, ...] = ("confirmed", "corrected", "not_true", "wrong_goal")
CLAIM_STATES: tuple[str, ...] = ("guessed", "confirmed", "corrected", "not_true", "wrong_goal", "assumed")
USE_SCOPES: tuple[str, ...] = ("private", "project", "public")
ENCOUNTER_THING_KINDS: tuple[str, ...] = ("source", "representation")
ENCOUNTER_ACTS: tuple[str, ...] = (
    "opened", "heard", "read", "replayed", "slowed", "skipped",
    "stopped", "asked", "answered_check", "restated", "kept",
)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def normalize_decision(raw: str) -> Decision:
    cleaned = raw.strip().lower().replace("-", "_").replace(" ", "_")
    if cleaned in ("not_true", "false", "reject", "rejected"):
        return "not_true"
    if cleaned in ("confirm", "confirmed", "yes", "keep"):
        return "confirmed"
    if cleaned in ("correct", "corrected", "edit"):
        return "corrected"
    if cleaned in ("wrong_goal", "redirect", "contest", "contested"):
        return "wrong_goal"
    raise ValueError(f"Unknown review decision: {raw!r}. Expected confirmed, corrected, not_true, or wrong_goal.")


class WordTiming(BaseModel):
    model_config = ConfigDict(frozen=True)
    text: str
    start_sec: float
    end_sec: float
    char_start: Optional[int] = None
    char_end: Optional[int] = None


class MessageItem(BaseModel):
    model_config = ConfigDict(frozen=True)
    id: str
    text: str
    who: str = ""
    char_start: Optional[int] = None
    char_end: Optional[int] = None


class Source(BaseModel):
    """What someone said or wrote, kept whole."""

    model_config = ConfigDict(frozen=True)
    id: str
    sha256: str = ""
    kind: SourceKind = "text"
    text: str
    origin: str = ""
    timings: list[WordTiming] = Field(default_factory=list)
    messages: list[MessageItem] = Field(default_factory=list)

    @model_validator(mode="after")
    def _fill_hash(self) -> "Source":
        if not self.text:
            raise ValueError("source.text must not be empty")
        computed = sha256_hex(self.text)
        if self.sha256 and self.sha256 != computed:
            raise ValueError(f"source.sha256 mismatch: got {self.sha256}, computed {computed}")
        if not self.sha256:
            object.__setattr__(self, "sha256", computed)
        return self


class Quote(BaseModel):
    """A piece cut from a source, never typed by a model."""

    model_config = ConfigDict(frozen=True)
    id: str = ""
    source: str
    start_char: int = Field(..., ge=0)
    end_char: int = Field(..., ge=0)
    text: str = Field(..., min_length=1)
    before: str = ""
    after: str = ""
    start_sec: Optional[float] = None
    end_sec: Optional[float] = None
    message_id: Optional[str] = None
    match_kind: MatchKind = "exact"
    diff: str = ""

    @model_validator(mode="after")
    def _validate_and_id(self) -> "Quote":
        if self.end_char <= self.start_char:
            raise ValueError(f"end_char ({self.end_char}) must be > start_char ({self.start_char})")
        if not self.id:
            digest = sha256_hex(
                f"{self.source}:{self.start_char}:{self.end_char}:{self.text}:{self.match_kind}:{self.diff}"
            )[:16]
            object.__setattr__(self, "id", f"q_{digest}")
        return self


class Claim(BaseModel):
    """'This quote affirms or denies this label' (or a summary citing other claims)."""

    model_config = ConfigDict(frozen=True)
    id: str = Field(default_factory=lambda: f"c_{uuid.uuid4().hex[:12]}")
    label: str = Field(..., min_length=1)
    polarity: Polarity = "affirms"
    quotes: list[str] = Field(default_factory=list)
    wording: str = ""
    cites: list[str] = Field(default_factory=list)
    unanticipated: bool = False
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    reason: str = ""
    judge: str = ""
    made_at: str = Field(default_factory=utc_now_iso)

    @property
    def is_summary(self) -> bool:
        return len(self.cites) > 0

    @property
    def is_assumed(self) -> bool:
        return len(self.quotes) == 0 and len(self.cites) == 0


class ProposedClaim(BaseModel):
    """Output returned by a judge function before quotes are cut and stored."""

    label: str
    polarity: Polarity = "affirms"
    proposed_quotes: list[str] = Field(default_factory=list)
    sentence_numbers: list[int] = Field(default_factory=list)
    wording: str = ""
    unanticipated: bool = False
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    reason: str = ""
    judge: str = ""


class Review(BaseModel):
    """A named human's add-only decision on a claim (or redirect of a frame's aim)."""

    model_config = ConfigDict(frozen=True)
    id: str = Field(default_factory=lambda: f"r_{uuid.uuid4().hex[:12]}")
    claim: str
    who: str = Field(..., min_length=1)
    role: str = Field(..., min_length=1)
    decision: Decision
    corrected_value: Optional[str] = None
    when: str = Field(default_factory=utc_now_iso)
    device: str = ""


class Use(BaseModel):
    """Where a reviewed claim may go."""

    model_config = ConfigDict(frozen=True)
    id: str = Field(default_factory=lambda: f"u_{uuid.uuid4().hex[:12]}")
    claim: str
    scope: UseScope = "private"
    who: str = Field(..., min_length=1)
    when: str = Field(default_factory=utc_now_iso)
    withdrawn_when: Optional[str] = None


class StandingClaim(BaseModel):
    """Resolved view of a claim at read time."""

    claim: Claim
    state: ClaimState
    standing_wording: str
    standing_label: str
    latest_review: Optional[Review] = None
    stale: bool = False
    use_scope: UseScope = "private"
    withdrawn: bool = False
    resolved_quotes: list[Quote] = Field(default_factory=list)


class Encounter(BaseModel):
    """A record that a person met a pointer in an app at a time.

    Enforces the Encounter Protocol invariants:
    - Met is not known (never promotes to a Claim).
    - Source and re-presentation stay distinct (`thing_is`).
    - Pointers and acts are stored; content is not.
    """

    model_config = ConfigDict(frozen=True)
    id: str = Field(default_factory=lambda: f"e_{uuid.uuid4().hex[:12]}")
    who: str = Field(..., min_length=1)
    app: str = Field(..., min_length=1)
    thing: str = Field(..., min_length=1)
    thing_is: EncounterThingKind = "source"
    maker: str = ""
    beside: str = ""
    axis: str = ""
    axis_author: str = ""
    act: EncounterAct = "read"
    when: str = Field(default_factory=utc_now_iso)


class StandingEncounter(BaseModel):
    """Resolved encounter carrying worked-out pass count, return gap, and fade state."""

    model_config = ConfigDict(frozen=True)
    encounter: Encounter
    pass_number: int = Field(..., ge=1)
    is_first_sight: bool
    gap_seconds: Optional[float] = None
    faded: bool = False


class AloudMirror(BaseModel):
    """Humble 'what I think you know, met, and might want to correct' mirror (IRIS + Prompt 3)."""

    model_config = ConfigDict(frozen=True)
    who: str = ""
    confirmed: list[dict] = Field(default_factory=list)
    questions: list[dict] = Field(default_factory=list)
    encounters: list[dict] = Field(default_factory=list)
    stale: list[dict] = Field(default_factory=list)
    spoken_lines: list[str] = Field(default_factory=list)
