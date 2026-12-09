"""Step 2 integration test: Ropemate studio wrap-up backed by `sourced-core` chat quotes, reviews, and uses."""

from __future__ import annotations

import pathlib
import sys

import pytest

from sourced_core import Store

ROPEBACK_STUDIO = next(
    (
        p
        for p in (
            pathlib.Path("/Users/bilalghalib/Projects/scripts/ropeback/engine/studio"),
            pathlib.Path("/Users/bilalghalib/Projects/scripts/ropemate/engine/studio"),
        )
        if p.is_dir()
    ),
    pathlib.Path("/Users/bilalghalib/Projects/scripts/ropeback/engine/studio"),
)


@pytest.mark.skipif(not ROPEBACK_STUDIO.is_dir(), reason="Requires local sibling ropeback checkout")
def test_ropemate_wrapup_anchors_messages_and_records_confirmed_uses(tmp_path: pathlib.Path) -> None:
    if str(ROPEBACK_STUDIO) not in sys.path:
        sys.path.insert(0, str(ROPEBACK_STUDIO))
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

    # Ropeback stores sourced.db beside the ledger in P/studio/sourced.db (outside draft/ so the helper cannot read it)
    db_path = tmp_path / "studio" / "sourced.db"
    if not db_path.exists():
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


@pytest.mark.skipif(not ROPEBACK_STUDIO.is_dir(), reason="Requires local sibling ropeback checkout")
def test_ropeback_migration_conflict_preserves_both_ledgers_and_merges_records(tmp_path: pathlib.Path) -> None:
    from sourced_core import Claim, Source

    if str(ROPEBACK_STUDIO) not in sys.path:
        sys.path.insert(0, str(ROPEBACK_STUDIO))
    import importlib
    import wrapup
    importlib.reload(wrapup)

    draft = tmp_path / "draft"
    old_db = draft / "steward" / "sourced.db"
    new_db = tmp_path / "studio" / "sourced.db"

    # Seed a unique historical record in the legacy location
    s_old = Store(old_db)
    s_old.add_source(Source(id="chat:legacy", kind="chat", text="Keep the stone archway photograph on the home page."))
    q_old = s_old.cut_quote("chat:legacy", "Keep the stone archway photograph on the home page.").quotes[0]
    c_old = s_old.add_claim(Claim(id="c_legacy_only", label="design.hero", quotes=[q_old.id], wording="Keep archway hero"))
    s_old.review(c_old.id, who="Santi", role="client", decision="confirmed")
    s_old.close()

    # Seed a distinct newer record in the new private studio location
    s_new = Store(new_db)
    s_new.add_source(Source(id="chat:new", kind="chat", text="Use warm cream paper behind the print gallery."))
    q_new = s_new.cut_quote("chat:new", "Use warm cream paper behind the print gallery.").quotes[0]
    c_new = s_new.add_claim(Claim(id="c_new_only", label="design.bg", quotes=[q_new.id], wording="Warm cream paper"))
    s_new.review(c_new.id, who="Santi", role="client", decision="confirmed")
    s_new.close()

    resolved_path = wrapup._sourced_db_path(draft)
    assert resolved_path == new_db
    assert not old_db.exists()

    # 1. Conflict backup file & operator discrepancy log MUST exist (zero data deleted!)
    backup_db = tmp_path / "studio" / "sourced.legacy-conflict.db"
    conflict_log = tmp_path / "studio" / "sourced-migration-conflict.log"
    assert backup_db.is_file()
    assert conflict_log.is_file()

    # 2. Both legacy and new confirmed records are recoverable and active in studio/sourced.db!
    merged = Store(new_db)
    standing_ids = {sc.claim.id for sc in merged.list_claims()}
    assert {"c_legacy_only", "c_new_only"}.issubset(standing_ids)
    merged.close()
