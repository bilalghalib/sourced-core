"""Step 2 integration test: Ropemate studio wrap-up backed by `sourced-core` chat quotes, reviews, and uses."""

from __future__ import annotations

import pathlib
import sys

import pytest

from sourced_core import Store

ROPEMATE_STUDIO = pathlib.Path("/Users/bilalghalib/Projects/scripts/ropemate/engine/studio")


@pytest.mark.skipif(not ROPEMATE_STUDIO.is_dir(), reason="Requires local sibling ropemate checkout")
def test_ropemate_wrapup_anchors_messages_and_records_confirmed_uses(tmp_path: pathlib.Path) -> None:
    if str(ROPEMATE_STUDIO) not in sys.path:
        sys.path.insert(0, str(ROPEMATE_STUDIO))
    import wrapup

    draft = tmp_path / "draft"
    (draft / "steward").mkdir(parents=True)
    (draft / "steward" / "decisions.md").write_text("# Decisions\n\n| Date | Decision | Who | Why |\n| --- | --- | --- | --- |\n", encoding="utf-8")
    (draft / "steward" / "notes.md").write_text("# Notes\n\nLasting context from conversations.\n", encoding="utf-8")

    cfg = {"client": "Santi", "steward": "Bilal", "agent_name": "Melbot"}
    msgs = [
        {"id": "m_001", "who": "Santi", "text": "Hey, can you nudge the logo two pixels left?"},
        {"id": "m_002", "who": "Santi", "text": "I really prefer simple pages with images first and no busy sidebars."},
        {"id": "m_003", "who": "Santi", "text": "From now on let's keep the portfolio titles in French."},
    ]

    items, cost = wrapup.propose(cfg, draft, msgs, scripted=True)
    assert cost == 0.0
    assert len(items) == 2

    # Every proposed wrap-up item carries its exact cut quote, message_id, and sourced claim_id
    for it in items:
        assert it.get("quote")
        assert it.get("message_id") in ("m_002", "m_003")
        assert it.get("claim_id")
        assert it.get("match_kind") == "exact"

    db_path = draft / "steward" / "sourced.db"
    assert db_path.exists()
    store = Store(db_path)
    for it in items:
        sc = store.resolve_claim(it["claim_id"])
        assert sc.state == "guessed"
        assert sc.resolved_quotes[0].message_id == it["message_id"]
    store.close()

    # Applying wrap-up saves markdown AND records confirmed review + use scope in steward/sourced.db
    done, skipped = wrapup.apply(draft, items, who="Santi", today="2026-11-27")
    assert len(done) == 2 and skipped == []
    assert "portfolio titles in French" in (draft / "steward" / "decisions.md").read_text(encoding="utf-8")

    store = Store(db_path)
    for it in items:
        sc = store.resolve_claim(it["claim_id"])
        assert sc.state == "confirmed"
        assert sc.use_scope == "project"
        revs = store.list_reviews(it["claim_id"])
        assert len(revs) == 1 and revs[0].who == "Santi" and revs[0].role == "client"
    store.close()
