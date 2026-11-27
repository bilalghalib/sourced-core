"""Layer 2: Deterministic capability & move step over a `Frame` and active `StandingClaim`s.

Separates control-flow from prose generation:
- Bulk research (VIA / Erowid / Transcript Explorer) uses Layer 1 (`Store`) alone.
- Interactive & agentic apps (Cursive Ask, Ropemate, Morning Desk) call `step()` to pick the
  permitted move/capability and explicit assumption basis before an LLM writes smooth prose.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Optional

from .models import StandingClaim
from .settings import Frame

AssumptionBasis = Literal["confirmed", "author_aim", "guess", "none"]


@dataclass(frozen=True)
class CapabilitySpec:
    id: str
    move: str
    when_aim: str = ""
    medium: str = "prose"
    requires_confirmed: bool = False


@dataclass(frozen=True)
class StepDecision:
    capability: str
    move: str
    medium: str
    assumption: str
    assumption_basis: AssumptionBasis
    assumption_claim_id: Optional[str]
    why: str


def step(
    frame: Frame,
    claims: list[StandingClaim],
    capabilities: list[CapabilitySpec],
    *,
    person_redirect_move: str = "",
    person_redirect_note: str = "",
) -> StepDecision:
    """Select the next permitted capability deterministically from `(frame, claims, capabilities)`."""
    if not capabilities:
        raise ValueError("capabilities must not be empty")

    confirmed = [c for c in claims if c.state in ("confirmed", "corrected") and not c.stale and not c.withdrawn]
    by_move = {cap.move: cap for cap in capabilities}

    # 1. Explicit person redirect (`wrong_goal`) always overrides the frame author's default move
    if person_redirect_move and person_redirect_move in by_move:
        chosen = by_move[person_redirect_move]
        return StepDecision(
            capability=chosen.id,
            move=chosen.move,
            medium=chosen.medium,
            assumption=person_redirect_note,
            assumption_basis="confirmed" if person_redirect_note else "none",
            assumption_claim_id=None,
            why=f"Switched to {chosen.move} because you redirected the activity aim.",
        )

    # 2. Check if a confirmed claim explicitly selects a move (`aim.<move>`)
    for sc in reversed(confirmed):
        if sc.standing_label.startswith("aim."):
            target_move = sc.standing_label.split("aim.", 1)[1]
            if target_move in by_move:
                chosen = by_move[target_move]
                return StepDecision(
                    capability=chosen.id,
                    move=chosen.move,
                    medium=chosen.medium,
                    assumption=sc.standing_wording or sc.standing_label,
                    assumption_basis="confirmed",
                    assumption_claim_id=sc.claim.id,
                    why=f"Following your confirmed aim ({chosen.move}).",
                )

    # 3. Otherwise follow the frame author's default move, exposing `author_aim` transparently
    if frame.default_move and frame.default_move in by_move:
        chosen = by_move[frame.default_move]
        if not chosen.requires_confirmed or confirmed:
            return StepDecision(
                capability=chosen.id,
                move=chosen.move,
                medium=chosen.medium,
                assumption=frame.aim,
                assumption_basis="author_aim" if frame.aim else "none",
                assumption_claim_id=None,
                why=f"Following {frame.author or 'activity'} aim: {frame.aim}" if frame.aim else f"Default move {chosen.move}.",
            )

    # 4. Safe fallback: first capability that does not require confirmed claims
    fallback = next((c for c in capabilities if not c.requires_confirmed), capabilities[0])
    return StepDecision(
        capability=fallback.id,
        move=fallback.move,
        medium=fallback.medium,
        assumption="",
        assumption_basis="none",
        assumption_claim_id=None,
        why=f"Selected fallback capability {fallback.id}.",
    )
