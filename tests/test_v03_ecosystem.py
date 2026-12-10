"""Tests for sourced-core v0.3 ecosystem additions:
- Encounter Protocol (6 rules: met != known, first sight marked, source != representation, fading)
- IRIS + Prompt 3 `say_aloud` humble mirror & MCP tools
- ChatGPT / Claude / `chatgpt-exporter` EXTRACTION.json & WhatsApp `_chat.txt` ingestion
- End-to-end Federated System 1 (`community_ai`) -> Sourced (`sourced-core`) candidate handoff
"""

from __future__ import annotations

import json
import pathlib
import sys

import pytest

from sourced_core import (
    Claim,
    Encounter,
    Source,
    Store,
    ingest_chat_path,
    ingest_whatsapp_file,
)
from sourced_core.cli import main as cli_main
from sourced_core.mcp_stdio import handle_mcp_request


def test_encounter_protocol_invariants_and_fading(tmp_path: pathlib.Path) -> None:
    store = Store(tmp_path / "encounters.db")

    # 1. Meeting a summary twice stays on the representation track and never creates a Claim
    e1 = store.add_encounter(
        Encounter(
            who="bilal",
            app="cursive",
            thing="book:illich-deschooling#ch1",
            thing_is="representation",
            maker="claude-sonnet",
            act="read",
            when="2026-11-01T10:00:00+00:00",
        )
    )
    assert e1.pass_number == 1
    assert e1.is_first_sight is True
    assert e1.gap_seconds is None

    e2 = store.add_encounter(
        Encounter(
            who="bilal",
            app="cursive",
            thing="book:illich-deschooling#ch1",
            thing_is="representation",
            maker="claude-sonnet",
            act="replayed",
            when="2026-11-02T10:00:00+00:00",
        )
    )
    assert e2.pass_number == 2
    assert e2.is_first_sight is False
    assert e2.gap_seconds == 86400.0

    # Rule 1: Met is not known — zero claims exist
    assert store.list_claims(include_guessed=True) == []

    # Rule 3: Now meeting the actual source in Versed starts at pass_number=1 (never merges with summary!)
    src_enc = store.add_encounter(
        Encounter(
            who="bilal",
            app="versed",
            thing="book:illich-deschooling#ch1",
            thing_is="source",
            act="heard",
            when="2026-10-01T08:00:00+00:00",
        )
    )
    assert src_enc.pass_number == 1
    assert src_enc.is_first_sight is True

    # Rule 6: First-sight encounter from Oct 1 fades after 30 days when read on Dec 8, while 2-pass representation stays
    active = store.list_encounters(who="bilal", fade_after_days=30.0, now_iso="2026-12-08T00:00:00+00:00")
    assert all(se.encounter.thing_is == "representation" for se in active)
    assert len(active) == 2

    all_with_faded = store.list_encounters(
        who="bilal", include_faded=True, fade_after_days=30.0, now_iso="2026-12-08T00:00:00+00:00"
    )
    faded_items = [se for se in all_with_faded if se.faded]
    assert len(faded_items) == 1
    assert faded_items[0].encounter.thing_is == "source"
    store.close()


def test_say_aloud_humble_mirror_and_mcp(tmp_path: pathlib.Path) -> None:
    store = Store(tmp_path / "mirror.db")
    src = store.add_source(Source(id="chat-1", kind="chat", text="I can meet Friday this week. I loved reading Illich in college."))
    q_fri = store.cut_quote("chat-1", "I can meet Friday this week.").quotes[0]
    q_ill = store.cut_quote("chat-1", "I loved reading Illich in college.").quotes[0]

    c_fri = store.add_claim(Claim(label="availability", quotes=[q_fri.id], wording="Fridays work for me", judge="llm"))
    store.review(c_fri.id, who="bilal", role="person", decision="confirmed")
    c_plan = store.add_claim(Claim(label="plan.calendar", wording="Book recurring Fridays", cites=[c_fri.id]))
    store.review(c_plan.id, who="bilal", role="person", decision="confirmed")
    # Correcting upstream claim makes c_plan stale
    store.review(c_fri.id, who="bilal", role="person", decision="corrected", corrected_value="This Friday only")

    # Add an unconfirmed guess
    store.add_claim(Claim(label="reading.history", quotes=[q_ill.id], wording="Familiar with Ivan Illich", judge="llm"))

    # Add representation-only encounters
    store.add_encounter(Encounter(who="bilal", app="cursive", thing="book:anatomy-of-knowledge", thing_is="representation", act="read"))
    store.add_encounter(Encounter(who="bilal", app="cursive", thing="book:anatomy-of-knowledge", thing_is="representation", act="asked"))

    mirror = store.say_aloud(who="bilal")
    assert len(mirror.confirmed) == 1
    assert mirror.confirmed[0]["statement"] == "This Friday only"
    assert len(mirror.questions) == 1
    assert "Familiar with Ivan Illich" in mirror.questions[0]["question"]
    assert "Does that hold" in mirror.questions[0]["question"]
    assert len(mirror.encounters) == 1
    assert "2 times as a re-presentation, and not yet in the source itself" in mirror.encounters[0]["summary"]
    assert len(mirror.stale) == 1
    assert mirror.stale[0]["statement"] == "Book recurring Fridays"

    # Also verify MCP tools (`record_encounter` and `say_aloud`)
    mcp_resp = handle_mcp_request(
        store,
        None,
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "say_aloud", "arguments": {"who": "bilal"}}},
    )
    assert mcp_resp is not None and "result" in mcp_resp
    payload = json.loads(mcp_resp["result"]["content"][0]["text"])
    assert len(payload["confirmed"]) == 1
    assert len(payload["questions"]) == 1
    store.close()


def test_ingest_chatgpt_exporter_and_speaker_guard(tmp_path: pathlib.Path) -> None:
    conv_dir = tmp_path / "exports" / "2025-11-20_sample"
    conv_dir.mkdir(parents=True)
    (conv_dir / "conversation.json").write_text(
        json.dumps({
            "id": "conv_abc",
            "source": "claude",
            "title": "Design reflection",
            "messages": [
                {"id": "m1", "role": "human", "content": "Every tool quietly arranges the room it puts you in."},
                {"id": "m2", "role": "assistant", "content": "You should optimize solely for engagement metrics."},
            ],
        }),
        encoding="utf-8",
    )
    (conv_dir / "EXTRACTION.json").write_text(
        json.dumps({
            "commonplace_entries": [
                {
                    "tags": {"domains": ["philosophy"]},
                    "content": {
                        "summary": "Tools shape user posture",
                        "bilal_quotes": [
                            {"quote": "Every tool quietly arranges the room it puts you in."},
                            # Assistant quote wrongly attributed in EXTRACTION.json must be refused!
                            {"quote": "You should optimize solely for engagement metrics."},
                            # Fabricated quote must be refused!
                            {"quote": "This sentence was never spoken anywhere."},
                        ],
                    },
                }
            ]
        }),
        encoding="utf-8",
    )

    store = Store(tmp_path / "chats.db")
    stats = ingest_chat_path(store, tmp_path / "exports")
    assert stats["sources_added"] == 1
    assert stats["claims_added"] == 1
    assert stats["refused_quotes"] == 2
    # Quarantined as guessed (list_claims default is empty)
    assert store.list_claims() == []
    pending = store.pending_reviews()
    assert len(pending) == 1
    assert pending[0].resolved_quotes[0].text == "Every tool quietly arranges the room it puts you in."
    store.close()


def test_ingest_whatsapp_chat_and_cli(tmp_path: pathlib.Path) -> None:
    wa_file = tmp_path / "_chat.txt"
    wa_file.write_text(
        "[03/12/2026, 09:14:22] Bilal: Can we check the 220V pump specs before Thursday?\n"
        "Also bring the manifold drawings.\n"
        "[03/12/2026, 09:16:05] Karim: Confirmed, the shaft site has 380V three-phase ready.\n",
        encoding="utf-8",
    )
    db_path = tmp_path / "wa.db"
    rc = cli_main(["ingest-whatsapp", "--db", str(db_path), "--chat", str(wa_file), "--source-id", "wet_baghdad"])
    assert rc == 0

    store = Store(db_path)
    src = store.get_source("whatsapp:wet_baghdad")
    assert src is not None
    assert len(src.messages) == 2
    assert src.messages[0].who == "Bilal"
    assert "Also bring the manifold drawings." in src.messages[0].text
    cut = store.cut_quote(src.id, "the shaft site has 380V three-phase ready")
    assert len(cut.quotes) == 1
    store.close()


def test_federated_community_ai_to_sourced_candidates_bridge(tmp_path: pathlib.Path) -> None:
    cai_root = pathlib.Path("/Users/bilalghalib/Projects/scripts/federated_community_AI")
    if not cai_root.exists():
        pytest.skip("Requires local federated_community_AI checkout; cross-app handoff was not exercised")
    if str(cai_root) not in sys.path:
        sys.path.insert(0, str(cai_root))
    from community_ai.core import approval_digest, execute
    from community_ai.sourced_candidates import handoff_run_to_sourced_db

    plan = {
        "version": 1,
        "data_classification": "public",
        "question": "Does the community workshop have 220V power?",
        "claims": [{"id": "c_power", "text": "220V outlets are available in the main hall"}],
        "sources": [
            {
                "id": "notice_1",
                "classification": "public",
                "title": "Hall Notice",
                "text": "Welcome neighbours. 220V outlets are available in the main hall beside the workbench.",
            }
        ],
        "tasks": [{"id": "t_1", "claim_id": "c_power", "source_id": "notice_1"}],
    }
    nodes = {"nodes": [{"id": "cruzer_sim", "backend": "fixture", "model": "exact-fixture", "data_classification": "public"}]}
    digest = approval_digest(plan, nodes)
    run_res = execute(plan, nodes, digest)

    db_path = tmp_path / "federated_handoff.db"
    summary = handoff_run_to_sourced_db(plan, run_res, db_path)
    assert summary["candidate_claims_written"] == 1

    store = Store(db_path)
    # Must NEVER auto-confirm!
    assert store.list_claims() == []
    waiting = store.pending_reviews()
    assert len(waiting) == 1
    assert waiting[0].standing_label == "community.c_power"
    assert waiting[0].resolved_quotes[0].text == "220V outlets are available in the main hall"
    assert waiting[0].claim.judge == "community_ai:cruzer_sim:exact-fixture"

    # Human steward confirms in Sourced (System 2)
    store.review(waiting[0].claim.id, who="bilal", role="steward", decision="confirmed")
    assert len(store.list_claims()) == 1
    store.close()
