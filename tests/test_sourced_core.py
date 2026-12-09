"""Unit tests for `sourced-core` covering all six record rules, settings, and review sheets."""

from __future__ import annotations

import pathlib
import pytest

from sourced_core import (
    Claim,
    Frame,
    LabelSpec,
    MessageItem,
    ProposedClaim,
    Source,
    Store,
    WordTiming,
    check_quote,
    load_frame,
    load_settings,
    reanchor_quote,
)


def _sample_transcript() -> Source:
    words = [
        ("We", 10.0, 10.2),
        ("can", 10.2, 10.4),
        ("go", 10.4, 10.6),
        ("over", 10.6, 10.9),
        ("the", 10.9, 11.0),
        ("hour,", 11.0, 11.5),
        ("interlude", 12.0, 14.0),
        ("words", 14.0, 14.5),
        ("here,", 14.5, 15.0),
        ("and", 15.2, 15.4),
        ("hear", 15.4, 15.7),
        ("every", 15.7, 16.0),
        ("voice", 16.0, 16.4),
        ("from", 16.4, 16.6),
        ("community.", 16.6, 17.2),
    ]
    text = " ".join(w[0] for w in words)
    timings = [WordTiming(text=w[0], start_sec=w[1], end_sec=w[2]) for w in words]
    return Source(id="mtg-1", kind="transcript", text=text, origin="https://youtu.be/demo", timings=timings)


def test_five_quote_outcomes_and_word_timings() -> None:
    src = _sample_transcript()

    # 1. Exact
    r_exact = check_quote(src, "We can go over the hour,")
    assert r_exact.outcome == "exact"
    assert len(r_exact.quotes) == 1
    q = r_exact.quotes[0]
    assert q.text == "We can go over the hour,"
    assert q.start_sec == 10.0
    assert q.end_sec == 11.5

    # 2. Normalised (punctuation & casing differ, 100% same word sequence -> cuts source's own chars!)
    r_norm = check_quote(src, "we can go over the hour")
    assert r_norm.outcome == "normalised"
    assert r_norm.quotes[0].text == "We can go over the hour"

    # 3. Stitched (`...` becomes two separate cut quotes, never saved as one joined string)
    r_stitch = check_quote(src, "We can go over the hour... hear every voice from community.")
    assert r_stitch.outcome == "stitched"
    assert len(r_stitch.quotes) == 2
    assert r_stitch.quotes[0].text == "We can go over the hour"
    assert r_stitch.quotes[1].text == "hear every voice from community."
    assert r_stitch.quotes[1].start_sec == 15.4

    # 4. Near (reworded word -> flagged with diff, cuts source's actual text)
    r_near = check_quote(src, "to hear every voice from community")
    assert r_near.outcome == "near"
    assert r_near.quotes[0].text == "hear every voice from community."
    assert "[-to-]" in r_near.diff

    # 5. Not found (invented text -> refused)
    r_miss = check_quote(src, "Completely fabricated budget cut sentence")
    assert r_miss.outcome == "not_found"
    assert r_miss.quotes == []


def test_reanchor_survives_transcript_cleanup() -> None:
    src = _sample_transcript()
    q = check_quote(src, "hear every voice from community.").quotes[0]

    cleaned = Source(
        id="mtg-1-v2",
        kind="transcript",
        text="[Cleaned Header Added]\n\n" + src.text.replace("interlude words here, ", ""),
    )
    # Raw character offsets now point to the wrong characters
    assert cleaned.text[q.start_char : q.end_char] != q.text
    # Re-anchoring via exact text + 32-char surroundings recovers it cleanly
    recovered = reanchor_quote(q, cleaned)
    assert recovered is not None
    assert recovered.text == "hear every voice from community."
    assert cleaned.text[recovered.start_char : recovered.end_char] == recovered.text


def test_chat_message_pointer(tmp_path: pathlib.Path) -> None:
    m1 = "Morning! Can we move the Wildwood gallery second?"
    m2 = "Sure, let's put Wildwood right after Giovanni's Island."
    full = f"{m1}\n{m2}"
    src = Source(
        id="chat-1",
        kind="chat",
        text=full,
        messages=[
            MessageItem(id="msg_101", who="santi", text=m1),
            MessageItem(id="msg_102", who="steward", text=m2),
        ],
    )
    store = Store(tmp_path / "chat.db")
    store.add_source(src)
    res = store.cut_quote("chat-1", "move the Wildwood gallery second?")
    assert res.outcome == "exact"
    assert res.quotes[0].message_id == "msg_101"
    store.close()


def test_reviews_append_only_speaker_decoupled_and_assumed_excluded(tmp_path: pathlib.Path) -> None:
    store = Store(tmp_path / "sourced.db")
    src = _sample_transcript()
    store.add_source(src)
    q = store.cut_quote(src.id, "We can go over the hour,").quotes[0]

    theme_claim = store.add_claim(Claim(label="policy.public-comment", quotes=[q.id], confidence=0.85, judge="llm"))
    spk_claim = store.add_speaker_claim(q.id, "Board Member", confidence=0.6)
    assumed_claim = store.add_claim(Claim(label="policy.assumed-prior", quotes=[], wording="Assumed background"))

    assert store.resolve_claim(assumed_claim.id).state == "assumed"
    assert "policy.assumed-prior" not in store.counts_by_label(confirmed_only=False)

    # Correct speaker in second app — quote text & theme claim stay untouched!
    store.review(spk_claim.id, who="bilal", role="researcher", decision="corrected", corrected_value="Board President Buchek")
    assert len(store.list_reviews(spk_claim.id)) == 1
    assert store.speaker_for_quote(q.id).standing_wording == "Board President Buchek"
    assert store.get_quote(q.id).text == "We can go over the hour,"

    # Confirm theme claim, then mark not_true — history keeps both reviews!
    store.review(theme_claim.id, who="bilal", role="researcher", decision="confirmed")
    assert store.counts_by_label(confirmed_only=True) == {"policy.public-comment": 1}
    store.review(theme_claim.id, who="bilal", role="researcher", decision="not_true")
    assert len(store.list_reviews(theme_claim.id)) == 2
    assert store.counts_by_label(confirmed_only=False).get("policy.public-comment", 0) == 0
    store.close()


def test_summary_cites_goes_stale_and_rule6_blocks_summary_in_judge(tmp_path: pathlib.Path) -> None:
    store = Store(tmp_path / "weave.db")
    src = _sample_transcript()
    store.add_source(src)
    q1 = store.cut_quote(src.id, "We can go over the hour,").quotes[0]
    q2 = store.cut_quote(src.id, "hear every voice from community.").quotes[0]

    c1 = store.add_claim(Claim(label="policy.flexibility", quotes=[q1.id], wording="Hour can be extended", made_at="2026-11-26T10:00:00+00:00"))
    c2 = store.add_claim(Claim(label="community.inclusion", quotes=[q2.id], wording="All voices heard", made_at="2026-11-26T10:00:00+00:00"))
    store.review(c1.id, who="alice", role="researcher", decision="confirmed")
    store.review(c2.id, who="alice", role="researcher", decision="confirmed")

    summary = store.add_claim(
        Claim(
            label="summary.public-comment",
            cites=[c1.id, c2.id],
            wording="The board extends public-comment time so every community voice is heard.",
            made_at="2026-11-26T10:05:00+00:00",
        )
    )
    assert store.resolve_claim(summary.id).stale is False

    # Rule 6: Feeding a summary/Claim into run_judge is strictly forbidden
    frame = Frame(pick="many", labels=[LabelSpec(name="policy.flexibility")])
    with pytest.raises(TypeError, match="Rule 6"):
        store.run_judge(summary, frame, lambda s, f: [ProposedClaim(label="policy.flexibility")])

    # Withdrawing or rejecting a cited claim marks the summary stale on read
    store.withdraw_use(c2.id, who="participant")
    assert store.resolve_claim(summary.id).stale is True
    store.close()


def test_settings_frame_and_review_sheet_roundtrip(tmp_path: pathlib.Path) -> None:
    frame_file = tmp_path / "questions.yaml"
    frame_file.write_text(
        "pick: many\nlabels:\n  - trust.in-the-board\n  - meeting.date: {value: date}\n",
        encoding="utf-8",
    )
    cfg_file = tmp_path / "sourced.yaml"
    cfg_file.write_text(
        "name: grand-rapids\nsource: transcript\nframe: questions.yaml\njudge: llm\nconfirm: researcher\nuse: private\nstore: ./gr.db\n",
        encoding="utf-8",
    )
    cfg = load_settings(cfg_file)
    fr = load_frame(cfg.frame)
    assert fr.pick == "many"
    assert fr.label_names == ["trust.in-the-board", "meeting.date"]
    assert fr.labels[1].value_type == "date"

    store = Store(cfg.store)
    src = _sample_transcript()
    store.add_source(src)
    q = store.cut_quote(src.id, "to hear every voice from community").quotes[0]
    c = store.add_claim(Claim(label="trust.in-the-board", quotes=[q.id], confidence=0.8))

    sheet = tmp_path / "review.csv"
    assert store.export_review_sheet(sheet, near_only=True) == 1
    import csv

    with sheet.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        fieldnames = list(reader.fieldnames or [])
        rows = list(reader)
    rows[0]["decision"] = "confirmed"
    with sheet.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    assert store.import_review_sheet(sheet, who="bilal", role="researcher") == 1
    assert store.resolve_claim(c.id).state == "confirmed"
    store.close()


def test_grand_rapids_and_contraction_boundary_cases(tmp_path: pathlib.Path) -> None:
    """Lock the exact boundary between `normalised`, `stitched`, and `near` from the 3-meeting pilot."""
    src_text = (
        "Previously: we all need to think globally and act locally at this very moment. "
        "Next speaker: this is a, A business meeting. "
        "Closing: But don't want to waste your time watching me trying to find my way around this. "
        "Arabic: وعليهم عون، فإن ذاكرون من عوارض النفس."
    )
    src = Source(id="pilot-edges", kind="transcript", text=src_text)
    store = Store(tmp_path / "edges.db")
    store.add_source(src)

    # 1. Grand Rapids idx 12: Capitalization/punctuation only -> `normalised`
    r_gr12 = store.cut_quote(src.id, "We all need to think globally and act locally at this very moment")
    assert r_gr12.outcome == "normalised"
    assert r_gr12.quotes[0].text == "we all need to think globally and act locally at this very moment."

    # 2. Grand Rapids idx 40: Deleted stuttered word ("a" vs "a, A") -> `near` (word count changed)
    r_gr40 = store.cut_quote(src.id, "this is a business meeting.")
    assert r_gr40.outcome == "near"
    assert r_gr40.quotes[0].text == "this is a, A business meeting."
    assert "a, A" in r_gr40.diff

    # 3. Curly apostrophe vs straight apostrophe -> `normalised`, NOT `near`
    r_curly = store.cut_quote(src.id, "but don’t want to waste your time watching me")
    assert r_curly.outcome == "normalised"
    assert r_curly.quotes[0].text == "But don't want to waste your time watching me"

    # 4. Expanded contraction ("do not" vs "don't") -> `near`, and MUST preserve "don't" in cut quote!
    r_expand = store.cut_quote(src.id, "do not want to waste your time watching me trying to find my way around this")
    assert r_expand.outcome == "near"
    assert r_expand.quotes[0].text.startswith("don't want to waste your time")
    assert "don't" in r_expand.diff

    # 5. Same-span exact quote + near quote never overwrite each other's match_kind
    r_exact_same = store.cut_quote(src.id, "this is a, A business meeting.")
    assert r_exact_same.outcome == "exact"
    assert store.get_quote(r_exact_same.quotes[0].id).match_kind == "exact"
    assert store.get_quote(r_gr40.quotes[0].id).match_kind == "near"

    # 6. Multilingual Unicode (Arabic) exact + normalised punctuation
    r_ar = store.cut_quote(src.id, "وعليهم عون فإن ذاكرون من عوارض النفس")
    assert r_ar.outcome == "normalised"
    assert r_ar.quotes[0].text == "وعليهم عون، فإن ذاكرون من عوارض النفس."
    store.close()


def test_shared_quote_check_cases_fixture() -> None:
    import json

    fixture_path = pathlib.Path(__file__).resolve().parent / "quote_check_cases.json"
    data = json.loads(fixture_path.read_text(encoding="utf-8"))
    src = Source(id="shared-fixture", kind="transcript", text=data["source_text"])
    for case in data["cases"]:
        res = check_quote(src, case["proposed"])
        assert res.outcome == case["expected_outcome"], case["name"]
        assert [q.text for q in res.quotes] == case["expected_quotes"], case["name"]


def test_try_eval_and_judges_rank_by_wrong_claims() -> None:
    from sourced_core import evaluate_judges, format_try_table, load_eval_jsonl
    from sourced_core.judges import JudgeStats, make_cascade_judge, make_keyword_judge, make_numbered_llm_judge

    gold_path = pathlib.Path(__file__).resolve().parents[1] / "examples" / "eval_traps.jsonl"
    rows, frame = load_eval_jsonl(gold_path)

    # A mock LLM that points cleanly to sentence [1] on the negation trap and stays silent on empty turns
    def fake_transport(url: str, payload: dict) -> dict:
        prompt = payload["messages"][0]["content"]
        if "definitely not sad" in prompt:
            out = [{"label": "emotion.sadness", "polarity": "denies", "sentence_numbers": [1], "confidence": 0.95}]
        elif "simple pages" in prompt:
            out = [{"label": "taste.simplicity", "polarity": "affirms", "sentence_numbers": [1], "confidence": 0.92}]
        else:
            out = []
        import json

        return {"choices": [{"message": {"content": json.dumps(out)}}], "usage": {"cost": 0.0001}}

    llm_stats = JudgeStats()
    llm_fn = make_numbered_llm_judge(model="mock-llm", stats=llm_stats, transport=fake_transport)
    kw_fn = make_keyword_judge()
    casc_stats = JudgeStats()
    casc_fn = make_cascade_judge(kw_fn, llm_fn, stats=casc_stats)

    res = evaluate_judges(rows, frame, {"keyword": (kw_fn, None), "mock_llm": (llm_fn, llm_stats), "cascade": (casc_fn, casc_stats)})
    assert res[0].judge == "mock_llm"
    assert res[0].wrong_claims == 0
    assert res[0].quotes_clean_pct == 100.0
    table = format_try_table(res)
    assert "mock_llm" in table and "Wrong" in table


def test_friday_invariants_step_router_and_mcp_stdio(tmp_path: pathlib.Path) -> None:
    import io
    import json
    from sourced_core import CapabilitySpec, step
    from sourced_core.mcp_stdio import serve_mcp_stdio

    store = Store(tmp_path / "friday.db")
    src = store.add_source(Source(id="friday", kind="chat", text="I can meet Friday this week."))
    q = store.cut_quote("friday", "I can meet Friday this week.").quotes[0]
    guess = store.add_claim(Claim(label="availability", quotes=[q.id], wording="Fridays work for me", judge="llm"))

    # 1. Default list_claims() hides unreviewed guesses; set_use("public"|"project") is refused before review
    assert store.list_claims() == []
    with pytest.raises(ValueError, match="only confirmed or corrected"):
        store.set_use(guess.id, "public", who="app")

    # 2. Confirm guess + downstream plan, then correct guess -> "This Friday only"
    store.review(guess.id, who="bilal", role="person", decision="confirmed")
    assert store.set_use(guess.id, "project", who="bilal").scope == "project"
    plan = store.add_claim(Claim(label="plan.calendar", wording="Book Fridays", cites=[guess.id], made_at="2026-11-27T10:00:00+00:00"))
    store.review(plan.id, who="bilal", role="person", decision="confirmed")
    assert [c.standing_wording for c in store.list_claims()] == ["Fridays work for me", "Book Fridays"]

    store.review(guess.id, who="bilal", role="person", decision="corrected", corrected_value="This Friday only")
    # Downstream plan automatically drops out of list_claims() and appears in stale_claims()!
    assert [c.standing_wording for c in store.list_claims()] == ["This Friday only"]
    assert [c.standing_wording for c in store.stale_claims()] == ["Book Fridays"]
    with pytest.raises(ValueError, match="stale"):
        store.set_use(plan.id, "project", who="app")

    # Withdrawing use removes the claim from list_claims() too
    store.withdraw_use(guess.id, who="bilal")
    assert store.list_claims() == []

    # 3. Layer 2 `step()` deterministic capability routing + `wrong_goal` redirect
    frame = Frame(name="essay", author="Teacher", aim="Revise your claim using one detail", default_move="push_back")
    caps = [
        CapabilitySpec(id="cursive.push_back", move="push_back", medium="prose"),
        CapabilitySpec(id="cursive.answer", move="answer", medium="worksheet"),
    ]
    d1 = step(frame, [], caps)
    assert d1.capability == "cursive.push_back" and d1.assumption_basis == "author_aim"
    d2 = step(frame, [], caps, person_redirect_move="answer", person_redirect_note="Explain the assignment first")
    assert d2.capability == "cursive.answer" and d2.medium == "worksheet"
    store.close()

    # 4. Local MCP stdio roundtrip
    mcp_db = tmp_path / "mcp.db"
    reqs = "\n".join([
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize"}),
        json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {
            "name": "propose_claim",
            "arguments": {"source_id": "s1", "source_text": "I can meet Friday this week.", "quote": "I can meet Friday this week.", "label": "avail", "wording": "Fridays work"},
        }}),
        json.dumps({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "list_claims", "arguments": {}}}),
    ]) + "\n"
    out_buf = io.StringIO()
    serve_mcp_stdio(mcp_db, inp=io.StringIO(reqs), out=out_buf)
    resps = [json.loads(ln) for ln in out_buf.getvalue().splitlines() if ln.strip()]
    assert resps[0]["result"]["serverInfo"]["name"] == "sourced-core"
    prop_data = json.loads(resps[1]["result"]["content"][0]["text"])
    assert prop_data["state"] == "guessed"
    # Default MCP list_claims returns [] until reviewed!
    list_data = json.loads(resps[2]["result"]["content"][0]["text"])
    assert list_data["claims"] == []


def test_studio_frame_routes_only_to_available_allowed_moves(tmp_path: pathlib.Path) -> None:
    from sourced_core import CapabilitySpec, step
    from sourced_core.models import StandingClaim

    path = tmp_path / "frame.yaml"
    path.write_text(
        "name: revision\nauthor: Mira\naim: Help writers test a claim.\ndefault_move: push_back\n"
        "labels: [revision]\nallowed_redirects: [answer, organize]\n", encoding="utf-8",
    )
    frame = load_frame(path)
    caps = [
        CapabilitySpec("coach.challenge", "push_back"),
        CapabilitySpec("coach.explain", "answer"),
        CapabilitySpec("coach.plan", "organize", requires_confirmed=True),
        CapabilitySpec("coach.score", "score"),
    ]
    default = step(frame, [], caps)
    assert (default.capability, default.assumption) == ("coach.challenge", "Help writers test a claim.")
    assert frame.author == "Mira" and frame.label_names == ["revision"]
    assert step(frame, [], caps, person_redirect_move="answer").capability == "coach.explain"
    with pytest.raises(ValueError, match="outside this frame"):
        step(frame, [], caps, person_redirect_move="score")
    with pytest.raises(ValueError, match="no available host capability"):
        step(frame, [], caps, person_redirect_move="organize")
    with pytest.raises(ValueError, match="Default move"):
        step(frame, [], caps[1:])
    saved_aim = StandingClaim(
        claim=Claim(label="aim.score"), state="confirmed", standing_wording="Score this.",
        standing_label="aim.score",
    )
    assert step(frame, [saved_aim], caps).capability == "coach.challenge"
    frame.allowed_redirects = []
    with pytest.raises(ValueError, match="outside this frame"):
        step(frame, [], caps, person_redirect_move="answer")

    path.write_text("name: old-frame\ndefault_move: push_back\n", encoding="utf-8")
    legacy = load_frame(path)
    assert step(legacy, [], caps, person_redirect_move="unknown").move == "push_back"
    assert step(legacy, [saved_aim], caps, person_redirect_move="unknown").move == "score"
    assert step(legacy, [], caps, person_redirect_move="answer").move == "answer"


def test_check_prompt_sends_intent_only_after_a_saved_read(tmp_path, monkeypatch, capsys):
    import io
    import json
    from sourced_core import cli

    draft = tmp_path / "prompt.md"
    read = tmp_path / "cold.json"
    intent = tmp_path / "intent.md"
    draft.write_text("Ask one question.", encoding="utf-8")
    intent.write_text("Explain first when asked.", encoding="utf-8")
    calls = []
    cold = {"draft_sha256": "abc", "cases": [], "inferred_aim": "Reflect"}

    def transport(request, timeout):
        calls.append((request.full_url, json.loads(request.data)))
        result = cold if request.full_url.endswith("/read") else {"revised_prompt": "Explain on request."}
        return io.BytesIO(json.dumps(result).encode())

    monkeypatch.setattr(cli, "urlopen", transport)
    assert cli.main(["check-prompt", str(draft)]) == 0
    read.write_text(capsys.readouterr().out, encoding="utf-8")
    assert calls[0] == ("http://127.0.0.1:8000/v1/public/prompt-walkthrough/read", {"draft": "Ask one question."})
    with pytest.raises(SystemExit, match="both --read and --intent"):
        cli.main(["check-prompt", str(draft), "--intent", str(intent)])
    assert cli.main(["check-prompt", str(draft), "--read", str(read), "--intent", str(intent), "--author", "Mira"]) == 0
    assert calls[1][0].endswith("/revise")
    assert calls[1][1] == {"draft": "Ask one question.", "intent": "Explain first when asked.", "read": cold, "author": "Mira"}


def test_reimport_with_changed_text_reanchors_or_marks_stale(tmp_path: pathlib.Path) -> None:
    store = Store(tmp_path / "reimport.db")
    first = "I love simple pages. I want to book Fridays. Tea is good."
    store.add_source(Source(id="chat-1", kind="chat", text=first))
    q_fri = store.cut_quote("chat-1", "I want to book Fridays.").quotes[0]
    q_tea = store.cut_quote("chat-1", "Tea is good.").quotes[0]
    c_fri = store.add_claim(Claim(label="plan.day", quotes=[q_fri.id], wording="Book Fridays"))
    c_tea = store.add_claim(Claim(label="taste.tea", quotes=[q_tea.id]))
    store.review(c_fri.id, "bilal", "speaker", "confirmed")
    store.review(c_tea.id, "bilal", "speaker", "confirmed")
    brief = store.add_claim(Claim(label="brief.week", wording="Fridays with tea", cites=[c_fri.id, c_tea.id]))
    store.review(brief.id, "bilal", "speaker", "confirmed")
    assert {sc.claim.id for sc in store.list_claims()} == {c_fri.id, c_tea.id, brief.id}

    # The same conversation is ingested again: a line was added on top and one sentence was rewritten.
    second = "Edited on Monday. I love simple pages. I changed my mind about that day. Tea is good."
    store.add_source(Source(id="chat-1", kind="chat", text=second))

    # Words that are still there keep their quote id and move to where they now sit.
    tea_after = store.get_quote(q_tea.id)
    assert tea_after.text == "Tea is good."
    assert tea_after.start_char != q_tea.start_char
    assert second[tea_after.start_char : tea_after.end_char] == tea_after.text
    assert not store.resolve_claim(c_tea.id).stale

    # Words that are gone: the record of what was confirmed stays, but the claim no longer stands.
    fri_after = store.resolve_claim(c_fri.id)
    assert fri_after.stale and fri_after.state == "confirmed"
    assert fri_after.resolved_quotes[0].text == "I want to book Fridays."
    assert store.resolve_claim(brief.id).stale
    assert {sc.claim.id for sc in store.list_claims()} == {c_tea.id}
    assert {sc.claim.id for sc in store.stale_claims()} == {c_fri.id, brief.id}
    with pytest.raises(ValueError, match="stale"):
        store.set_use(c_fri.id, "project", "bilal")

    # Saving identical text again changes nothing; the words coming back re-anchors the quote.
    store.add_source(Source(id="chat-1", kind="chat", text=second))
    assert store.resolve_claim(c_fri.id).stale
    store.add_source(Source(id="chat-1", kind="chat", text="Restored. " + first))
    assert {sc.claim.id for sc in store.list_claims()} == {c_fri.id, c_tea.id, brief.id}
    assert store.get_quote(q_fri.id).start_char == q_fri.start_char + len("Restored. ")
    store.close()


def test_similarity_fallback_matches_rapidfuzz_and_shared_cases(monkeypatch: pytest.MonkeyPatch) -> None:
    import sourced_core.check as check_mod

    pairs = [("", ""), ("abc", ""), ("we can go", "we can go"), ("this is a business meeting", "this is a a business meeting"),
             ("وعليهم عون فإن", "وعليهم عون، فإن"), ("kitten sitting", "sitting kitten")]
    with_rapidfuzz = [check_mod._similarity(a, b) for a, b in pairs]
    monkeypatch.setattr(check_mod, "_rf_fuzz", None)
    assert [check_mod._similarity(a, b) for a, b in pairs] == with_rapidfuzz
    assert check_mod._similarity("abcd", "abxd") == 0.75
    test_shared_quote_check_cases_fixture()  # the shared cases hold without rapidfuzz too
