"""End-to-end cross-application handoff test:
Transcript Explorer (`sourced-core` SQLite) -> Federated Community AI -> `sourced-core`.
"""

from __future__ import annotations

import io
import json
import pathlib
import sys
from contextlib import redirect_stdout

import pytest

from sourced_core import Store
from sourced_core.cli import main as sourced_cli_main

COMMUNITY_AI_ROOT = pathlib.Path("/Users/bilalghalib/Projects/scripts/federated_community_AI")
GR_TRANSCRIPT = pathlib.Path("/Users/bilalghalib/Projects/scripts/transcript-explorer/grand-rapids-assemblyai.json")
GR_EXPORT = pathlib.Path("/Users/bilalghalib/Projects/scripts/transcript-explorer/export-grand-rapids-board-meeting-20251028-150049.json")


@pytest.mark.skipif(
    not (COMMUNITY_AI_ROOT.exists() and GR_TRANSCRIPT.exists() and GR_EXPORT.exists()),
    reason="Requires local Grand Rapids transcript export and sibling federated_community_AI checkout",
)
def test_transcript_explorer_to_community_ai_and_back_roundtrip(tmp_path: pathlib.Path) -> None:
    if str(COMMUNITY_AI_ROOT) not in sys.path:
        sys.path.insert(0, str(COMMUNITY_AI_ROOT))
    from community_ai.crm_transcripts import correct_speaker_in_sourced_db, load_quotes_from_sourced_db

    shared_db = tmp_path / "grand_rapids_shared.db"

    # 1. Transcript Explorer / sourced-core ingests the real Grand Rapids meeting & cuts exact word-timed quotes
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = sourced_cli_main([
            "ingest-transcript",
            "--db", str(shared_db),
            "--source-id", "grps_2025_10_28",
            "--transcript", str(GR_TRANSCRIPT),
            "--quotes-export", str(GR_EXPORT),
            "--origin", "https://youtu.be/p9MDvAVt1EQ",
        ])
    assert rc == 0
    ingest_summary = json.loads(buf.getvalue())
    assert ingest_summary["cut_timestamps_over_0_5s_off"] == 0

    # 2. Community AI opens the EXACT SAME SQLite file and inspects the first cut quote & audio moment
    cai_view = load_quotes_from_sourced_db(shared_db)
    assert len(cai_view["quotes"]) >= 41  # 41 exported items; 2 stitched items split into 2 separate quotes each -> 43
    target = cai_view["quotes"][0]
    original_quote_id = target["quote_id"]
    original_words = target["quote_text"]
    original_start_sec = target["start_sec"]
    original_end_sec = target["end_sec"]

    assert original_words == "We can go over the hour if we choose to do so, or we can reduce the time to two minutes"
    assert original_start_sec == 170.0
    assert target["timestamp_link"] == "https://youtu.be/p9MDvAVt1EQ?t=170s"
    assert target["speaker_role"] == "Board Chair or President"
    assert target["speaker_state"] == "guessed"

    # 3. A researcher/steward corrects the speaker inside Community AI
    correction = correct_speaker_in_sourced_db(
        shared_db,
        original_quote_id,
        "President Kim Buchek",
        who="bilal",
        role="researcher",
    )
    assert correction["state"] == "corrected"
    assert correction["standing_speaker"] == "President Kim Buchek"

    # 4. Re-open in `sourced-core` (and via `sourced-core show` CLI) — speaker is updated, history is preserved,
    #    and original quote words + timestamps are byte-for-byte untouched!
    store = Store(shared_db)
    q_after = store.get_quote(original_quote_id)
    assert q_after is not None
    assert q_after.text == original_words
    assert q_after.start_sec == original_start_sec
    assert q_after.end_sec == original_end_sec

    spk_standing = store.speaker_for_quote(original_quote_id)
    assert spk_standing is not None
    assert spk_standing.state == "corrected"
    assert spk_standing.standing_wording == "President Kim Buchek"
    assert spk_standing.claim.wording == "Board Chair or President"  # original diarizer guess preserved!
    assert len(store.list_reviews(spk_standing.claim.id)) == 1
    store.close()

    show_buf = io.StringIO()
    with redirect_stdout(show_buf):
        sourced_cli_main(["show", "--db", str(shared_db), "--quote-id", original_quote_id])
    shown = json.loads(show_buf.getvalue())
    assert shown[0]["speaker"] == "President Kim Buchek"
    assert shown[0]["speaker_state"] == "corrected"
    assert shown[0]["quote_text"] == original_words
    assert shown[0]["audio_link"] == "https://youtu.be/p9MDvAVt1EQ?t=170s"

    # 5. Redirecting a topic label via `wrong_goal` updates the standing label in BOTH sourced-core and Community AI
    #    while keeping the original provisional label and quote untouched!
    theme_claim_id = target["claim_id"]
    original_theme = target["theme"]
    store = Store(shared_db)
    store.review(theme_claim_id, who="bilal", role="researcher", decision="wrong_goal", corrected_value="public_comment_time_limits")
    resolved_theme = store.resolve_claim(theme_claim_id)
    assert resolved_theme.standing_label == "public_comment_time_limits"
    assert resolved_theme.claim.label == original_theme
    store.close()

    cai_after_redirect = load_quotes_from_sourced_db(shared_db)
    redirected_row = next(q for q in cai_after_redirect["quotes"] if q["quote_id"] == original_quote_id)
    assert redirected_row["theme"] == "public_comment_time_limits"
    assert redirected_row["original_theme"] == original_theme
    assert redirected_row["reviewer_status"] == "wrong_goal"
    assert redirected_row["quote_text"] == original_words

    show_buf2 = io.StringIO()
    with redirect_stdout(show_buf2):
        sourced_cli_main(["show", "--db", str(shared_db), "--quote-id", original_quote_id])
    shown_after_redirect = json.loads(show_buf2.getvalue())
    theme_shown = next(item for item in shown_after_redirect if item["claim_id"] == theme_claim_id)
    assert theme_shown["label"] == "public_comment_time_limits"
    assert theme_shown["original_label"] == original_theme
