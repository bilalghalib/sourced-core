"""Hostile review of 0.3.0 (10 Dec 2026): each test here failed on the released code.

Six behaviours that might have been intended were put to Bilal as questions. His answers of 10 and
13 Dec 2026 are built in, and each has its test below.
"""

import csv
import io
import json
import socket
import sqlite3
import threading
import unicodedata
import urllib.error
import urllib.request

import pytest

from sourced_core import Claim, MessageItem, Source, Store, WordTiming, check_quote
from sourced_core.mcp_stdio import serve_mcp_stdio
from sourced_core.serve import add_app, build_server

FRIDAY = "I can meet Friday this week."


def cut(source_text: str, proposed: str):
    res = check_quote(Source(id="s", text=source_text), proposed)
    return res.outcome, [q.text for q in res.quotes]


def friday_store(tmp_path, name="record.db"):
    store = Store(tmp_path / name)
    store.add_source(Source(id="chat-1", kind="chat", text=FRIDAY))
    quote = store.cut_quote("chat-1", FRIDAY).quotes[0]
    guess = store.add_claim(Claim(label="availability", quotes=[quote.id], wording="Fridays work for me", judge="llm"))
    return store, quote, guess


# ── Quotes that do not match their source ──

@pytest.mark.parametrize("source_text, proposed, whole_words", [
    ("I cannot meet Friday.", "I can", "I cannot"),
    ("I can't come on Friday.", "I can", "I can't"),
    ("That is illegal here.", "legal here", "illegal here"),
    ("We are unhappy with it.", "happy with it", "unhappy with it"),
])
def test_a_cut_through_the_middle_of_a_word_is_not_an_exact_quote(source_text, proposed, whole_words):
    outcome, quotes = cut(source_text, proposed)
    assert outcome == "near", "words that reverse the meaning must reach the reviewer flagged, never as exact"
    assert quotes == [whole_words]


def test_a_whole_word_match_is_preferred_over_an_earlier_one_inside_a_word():
    res = check_quote(Source(id="s", text="You know I said no."), "no")
    assert res.outcome == "exact" and res.quotes[0].start_char == len("You know I said ")


def test_scripts_without_spaces_may_still_be_quoted_anywhere():
    assert cut("我今天不能去开会。", "不能去") == ("exact", ["不能去"])


def test_a_vowelled_arabic_word_keeps_its_last_mark_when_cut():
    outcome, quotes = cut("قال: هذا كتابٌ مفيدٌ، نعم", "هذا كتابٌ, مفيدٌ")
    assert outcome == "normalised"
    assert quotes == ["هذا كتابٌ مفيدٌ"], "the tanween on the last word belongs to the quote"


def test_the_same_accented_words_typed_two_ways_are_the_same_words():
    composed = "Le café est fermé aujourd'hui."
    decomposed = unicodedata.normalize("NFD", composed)
    assert composed != decomposed
    assert cut(decomposed, "Le café est fermé") == ("normalised", [unicodedata.normalize("NFD", "Le café est fermé")])
    assert cut(composed, unicodedata.normalize("NFD", "Le café est fermé")) == ("normalised", ["Le café est fermé"])


def test_invisible_marks_and_tatweel_do_not_break_a_word():
    assert cut("‎I can meet‏ Friday this week", "I can meet Friday this week")[0] == "normalised"
    assert cut("من می‌خواهم بروم", "من میخواهم بروم")[0] == "normalised"
    assert cut("هذا كتـــاب جميل", "هذا كتاب جميل") == ("normalised", ["هذا كتـــاب جميل"])


def test_a_source_holding_a_nul_character_keeps_its_quotes(tmp_path):
    store = Store(tmp_path / "r.db")
    store.add_source(Source(id="a", text="before\x00 " + FRIDAY))
    quote = store.cut_quote("a", FRIDAY).quotes[0]
    claim = store.add_claim(Claim(label="availability", quotes=[quote.id]))
    store.review(claim.id, who="bilal", role="person", decision="confirmed")
    assert not store.resolve_claim(claim.id).stale


def test_a_quote_is_not_reanchored_inside_another_word(tmp_path):
    store = Store(tmp_path / "r.db")
    store.add_source(Source(id="c", text="I said no."))
    quote = store.cut_quote("c", "no").quotes[0]
    claim = store.add_claim(Claim(label="answer", quotes=[quote.id], wording="refuses"))
    store.review(claim.id, who="bilal", role="person", decision="confirmed")
    store.add_source(Source(id="c", text="I know that I said yes."))
    assert store.resolve_claim(claim.id).stale, "'no' survives only inside 'know'; the claim has lost its ground"


# ── What the person said yes to ──

def test_yes_after_a_correction_keeps_the_corrected_words(tmp_path):
    store, _, guess = friday_store(tmp_path)
    store.review(guess.id, who="bilal", role="person", decision="confirmed")
    plan = store.add_claim(Claim(label="plan.calendar", wording="Book Fridays", cites=[guess.id]))
    store.review(plan.id, who="bilal", role="person", decision="confirmed")
    store.review(guess.id, who="bilal", role="person", decision="corrected", corrected_value="This Friday only")
    # The claim page now shows "This Friday only" with a "Yes, that is right" button. Pressing it:
    store.review(guess.id, who="bilal", role="person", decision="confirmed")
    assert [c.standing_wording for c in store.list_claims()] == ["This Friday only"]
    assert [c.standing_wording for c in store.stale_claims()] == ["Book Fridays"], "the old plan must not come back"


def test_a_yes_cannot_swallow_the_persons_own_words(tmp_path):
    store, _, guess = friday_store(tmp_path)
    with pytest.raises(ValueError, match="corrected"):
        store.review(guess.id, who="bilal", role="person", decision="confirmed", corrected_value="This Friday only")
    assert store.list_reviews(guess.id) == []


def test_a_plan_cannot_dodge_a_correction_by_dating_itself(tmp_path):
    for made_at in ("9999-01-01T00:00:00+00:00", "2000-01-01T00:00:00-11:00"):
        store, _, guess = friday_store(tmp_path, f"{made_at[:4]}.db")
        store.review(guess.id, who="bilal", role="person", decision="confirmed")
        plan = store.add_claim(Claim(label="plan.calendar", wording="Book Fridays", cites=[guess.id], made_at=made_at))
        store.review(plan.id, who="bilal", role="person", decision="confirmed")
        store.review(guess.id, who="bilal", role="person", decision="corrected", corrected_value="This Friday only")
        assert [c.standing_wording for c in store.list_claims()] == ["This Friday only"]


def test_a_plan_made_after_the_correction_stands_even_in_the_same_second(tmp_path):
    store, _, guess = friday_store(tmp_path)
    store.review(guess.id, who="bilal", role="person", decision="corrected", corrected_value="This Friday only")
    plan = store.add_claim(Claim(label="plan.calendar", wording="Book this Friday", cites=[guess.id]))
    store.review(plan.id, who="bilal", role="person", decision="confirmed")
    assert not store.resolve_claim(plan.id).stale


def test_a_claim_cannot_rest_on_itself(tmp_path):
    store = Store(tmp_path / "r.db")
    store.add_claim(Claim(id="a", label="x"))
    store.add_claim(Claim(id="b", label="y", cites=["a"]))
    with pytest.raises(ValueError, match="cite itself"):
        store.add_claim(Claim(id="a", label="x", cites=["b"]))
    store.list_claims()


def test_a_record_that_already_holds_a_circle_can_still_be_read(tmp_path):
    store = Store(tmp_path / "r.db")
    store.add_claim(Claim(id="a", label="x"))
    store.add_claim(Claim(id="b", label="y", cites=["a"]))
    store.conn.execute("UPDATE claims SET cites_json = '[\"b\"]' WHERE id = 'a'")
    store.conn.commit()
    assert store.list_claims() == []
    assert {c.claim.id for c in store.stale_claims()} == {"a", "b"}


def test_long_chains_of_summaries_resolve_quickly(tmp_path):
    store, quote, _ = friday_store(tmp_path)
    for i in range(40):
        cites = [f"d{i - 1}", f"e{i - 1}"] if i else []
        for name in (f"d{i}", f"e{i}"):
            store.add_claim(Claim(id=name, label="a", quotes=[] if cites else [quote.id], cites=cites))
            store.review(name, who="bilal", role="person", decision="confirmed")
    assert store.resolve_claim("d39").state == "confirmed"  # took 2**40 steps before


# ── Records altered after confirmation ──

def test_a_review_landing_mid_save_still_freezes_the_claim(tmp_path):
    first, second = Store(tmp_path / "r.db"), Store(tmp_path / "r.db", )
    second.conn.execute("PRAGMA busy_timeout = 200")
    first.add_claim(Claim(id="race", label="a", wording="original words"))
    real_list_reviews = first.list_reviews
    landed = []

    def review_arrives_now(claim_id):
        seen = real_list_reviews(claim_id)
        if not landed:
            landed.append(True)
            try:
                second.review("race", who="bilal", role="person", decision="confirmed")
            except sqlite3.OperationalError:
                landed.append("had to wait")  # the save holds the record; the review lands after it
        return seen

    first.list_reviews = review_arrives_now
    try:
        first.add_claim(Claim(id="race", label="a", wording="REWRITTEN after yes"))
    except ValueError:
        pass
    first.list_reviews = real_list_reviews
    if "had to wait" in landed:
        second.review("race", who="bilal", role="person", decision="confirmed")
        reviewed_words = "REWRITTEN after yes"  # the yes came after the rewrite, so it is a yes to the rewrite
    else:
        reviewed_words = "original words"
    assert second.resolve_claim("race").standing_wording == reviewed_words
    with pytest.raises(ValueError, match="reviewed"):
        first.add_claim(Claim(id="race", label="a", wording="rewritten again"))


def test_the_file_itself_refuses_to_edit_a_review_or_a_reviewed_claim(tmp_path):
    store, _, guess = friday_store(tmp_path)
    store.review(guess.id, who="bilal", role="person", decision="confirmed")
    other_tool = sqlite3.connect(str(tmp_path / "record.db"))
    for statement in (
        "UPDATE reviews SET decision = 'not_true'",
        "DELETE FROM reviews",
        "UPDATE claims SET wording = 'Every day works for me'",
        "DELETE FROM claims",
    ):
        with pytest.raises(sqlite3.DatabaseError):
            other_tool.execute(statement)
    assert store.resolve_claim(guess.id).standing_wording == "Fridays work for me"


def test_an_unreviewed_guess_can_still_be_resaved(tmp_path):
    store, quote, guess = friday_store(tmp_path)
    store.add_claim(guess.model_copy(update={"wording": "Friday this week works"}))
    assert store.get_claim(guess.id).wording == "Friday this week works"


def test_saving_the_same_words_again_keeps_speakers_and_timings(tmp_path):
    store = Store(tmp_path / "r.db")
    store.add_source(Source(
        id="talk:1", kind="transcript", text=FRIDAY, origin="https://example.org/talk.mp3",
        timings=[WordTiming(text=FRIDAY, start_sec=1.0, end_sec=3.0, char_start=0, char_end=len(FRIDAY))],
        messages=[MessageItem(id="m1", who="human", text=FRIDAY, char_start=0, char_end=len(FRIDAY))],
    ))
    store.add_source(Source(id="talk:1", kind="transcript", text=FRIDAY))
    saved = store.get_source("talk:1")
    assert saved.origin == "https://example.org/talk.mp3" and len(saved.timings) == 1 and len(saved.messages) == 1


# ── Round trips through a spreadsheet ──

def sheet_rows(store, tmp_path):
    store.export_review_sheet(tmp_path / "sheet.csv")
    with (tmp_path / "sheet.csv").open(newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def write_sheet(path, rows, *, encoding="utf-8", delimiter=","):
    with path.open("w", newline="", encoding=encoding) as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), delimiter=delimiter)
        writer.writeheader()
        writer.writerows(rows)


@pytest.mark.parametrize("encoding, delimiter", [("utf-8-sig", ","), ("utf-8-sig", ";"), ("utf-8", ";"), ("utf-8", "\t")])
def test_a_sheet_saved_by_excel_imports(tmp_path, encoding, delimiter):
    store = Store(tmp_path / "r.db")
    store.add_source(Source(id="a", text="قال: هذا كتابٌ مفيدٌ، نعم\nline two; with, both"))
    arabic = store.add_claim(Claim(label="كتاب", quotes=[store.cut_quote("a", "هذا كتابٌ مفيدٌ").quotes[0].id], wording="الكتاب مفيد"))
    store.add_claim(Claim(label="b", quotes=[store.cut_quote("a", "line two; with, both").quotes[0].id]))
    rows = sheet_rows(store, tmp_path)
    assert rows[0]["quote_text"] == "هذا كتابٌ مفيدٌ"
    rows[0]["decision"] = "confirmed"
    write_sheet(tmp_path / "back.csv", rows, encoding=encoding, delimiter=delimiter)
    assert store.import_review_sheet(tmp_path / "back.csv", who="noor", role="researcher") == 1
    assert store.resolve_claim(arabic.id).state == "confirmed"


def test_a_correction_typed_without_a_decision_is_not_lost(tmp_path):
    store, _, guess = friday_store(tmp_path)
    rows = sheet_rows(store, tmp_path)
    rows[0]["corrected_value"] = "This Friday only"
    write_sheet(tmp_path / "back.csv", rows)
    assert store.import_review_sheet(tmp_path / "back.csv", who="noor", role="researcher") == 1
    assert store.resolve_claim(guess.id).standing_wording == "This Friday only"


def test_a_sheet_with_a_bad_row_imports_nothing(tmp_path):
    store, quote, guess = friday_store(tmp_path)
    second = store.add_claim(Claim(label="other", quotes=[quote.id], wording="w2"))
    rows = sheet_rows(store, tmp_path)
    rows[0]["decision"], rows[1]["decision"] = "confirmed", "banana"
    write_sheet(tmp_path / "back.csv", rows)
    with pytest.raises(ValueError, match="row 3"):
        store.import_review_sheet(tmp_path / "back.csv", who="noor", role="researcher")
    assert store.list_reviews(guess.id) == [] and store.list_reviews(second.id) == []
    rows[1]["decision"], rows[1]["corrected_value"] = "confirmed", "but also these words"
    write_sheet(tmp_path / "back.csv", rows)
    with pytest.raises(ValueError, match="row 3"):
        store.import_review_sheet(tmp_path / "back.csv", who="noor", role="researcher")
    assert store.list_reviews(guess.id) == []


# ── What one app can do to another through the server ──

@pytest.fixture()
def local(tmp_path):
    home = tmp_path / "home"
    httpd, token = build_server(tmp_path / "record.db", port=0, home=home, who="bilal")
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    class Local:
        base = f"http://127.0.0.1:{httpd.server_address[1]}"
        port = httpd.server_address[1]
        db = tmp_path / "record.db"
        versed = {"Authorization": f"Bearer {add_app(home, 'versed')}"}
        other = {"Authorization": f"Bearer {add_app(home, 'other-app')}"}

        def page(self):
            cookie = call(f"{self.base}/review?key={token}")[2]["Set-Cookie"].split(";")[0]
            return {"Cookie": cookie, "Origin": self.base, "Content-Type": "application/x-www-form-urlencoded"}

        def tool(self, name, args, headers):
            code, body, _ = call(f"{self.base}/v1/{name}", data=args, headers=headers)
            assert code == 200, body
            return json.loads(body)

    yield Local()
    httpd.shutdown()
    httpd.server_close()


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def call(url, *, data=None, headers=None):
    body = data if isinstance(data, (bytes, type(None))) else json.dumps(data).encode()
    req = urllib.request.Request(url, data=body, headers=headers or {})
    try:
        with urllib.request.build_opener(_NoRedirect).open(req, timeout=5) as r:
            return r.status, r.read().decode(), r.headers
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(), e.headers


def propose(local, headers, **over):
    args = {"source_id": "chat-1", "source_text": FRIDAY, "quote": FRIDAY, "label": "availability",
            "wording": "Fridays work for me", **over}
    return local.tool("propose_claim", args, headers)


def test_an_app_quoting_a_saved_talk_does_not_wipe_its_speakers_and_timings(local):
    store = Store(local.db)
    store.add_source(Source(
        id="talk:1", kind="transcript", text=FRIDAY, origin="https://example.org/talk.mp3",
        timings=[WordTiming(text=FRIDAY, start_sec=1.0, end_sec=3.0, char_start=0, char_end=len(FRIDAY))],
        messages=[MessageItem(id="m1", who="human", text=FRIDAY, char_start=0, char_end=len(FRIDAY))],
    ))
    propose(local, local.other, source_id="talk:1", quote="Friday")
    saved = store.get_source("talk:1")
    assert (saved.kind, saved.origin, len(saved.timings), len(saved.messages)) == ("transcript", "https://example.org/talk.mp3", 1, 1)


def test_typing_a_correction_and_pressing_enter_does_not_confirm_the_guess(local):
    claim_id = propose(local, local.versed)["claim_id"]
    # A browser sends the first button of the form when Enter is pressed in the text box.
    code, _, _ = call(f"{local.base}/review/act", headers=local.page(),
                      data=f"claim_id={claim_id}&decision=confirmed&corrected_value=This+Friday+only".encode())
    assert code == 303
    claim = local.tool("list_claims", {}, local.other)["claims"][0]
    assert (claim["state"], claim["wording"]) == ("corrected", "This Friday only")


def test_apps_and_the_person_can_tell_a_denial_from_an_affirmation(local):
    claim_id = propose(local, local.versed, source_id="d1", source_text="I am not vegetarian.",
                       quote="I am not vegetarian.", label="diet.vegetarian", wording="", polarity="denies")["claim_id"]
    page = local.page()
    card = call(f"{local.base}/claim/{claim_id}", headers=page)[1]
    assert "not diet.vegetarian" in card and "denies" in card
    call(f"{local.base}/review/act", headers=page, data=f"claim_id={claim_id}&decision=confirmed".encode())
    assert local.tool("list_claims", {}, local.other)["claims"][0]["polarity"] == "denies"
    spoken = local.tool("say_aloud", {}, local.other)["spoken_lines"]
    assert spoken[0].startswith("Confirmed under diet.vegetarian: not diet.vegetarian.")


def test_an_app_does_not_see_another_apps_unreviewed_guess_once_it_goes_stale(local):
    propose(local, local.versed, source_id="pay", source_text="My salary is ninety thousand.",
            quote="My salary is ninety thousand.", label="money", wording="earns 90k")
    store = Store(local.db)
    store.add_source(Source(id="pay", text="A new revision without those words."))  # the guess is now stale
    mirror = local.tool("say_aloud", {}, local.other)
    assert "earns 90k" not in json.dumps(mirror)
    assert "earns 90k" in json.dumps(local.tool("say_aloud", {}, local.versed)), "its own app still sees it"


def test_an_app_cannot_sign_an_encounter_as_another_app(local):
    local.tool("record_encounter", {"who": "bilal", "app": "versed", "thing": "book:1"}, local.other)
    assert [e.encounter.app for e in Store(local.db).list_encounters()] == ["other-app"]


def test_review_links_work_for_claim_ids_with_a_colon(local):
    store = Store(local.db)
    store.add_source(Source(id="talk:1", text=FRIDAY))
    store.add_claim(Claim(id="talk:1_c001", label="availability", quotes=[store.cut_quote("talk:1", FRIDAY).quotes[0].id]))
    link = propose(local, local.versed, source_id="talk:2")["review_url"]
    assert call(link, headers=local.page())[0] == 200
    assert call(f"{local.base}/claim/talk%3A1_c001", headers=local.page())[0] == 200


def test_malformed_calls_get_an_answer_instead_of_a_dropped_connection(local):
    for params in ([1], {"name": "list_claims", "arguments": "x"}):
        code, body, _ = call(f"{local.base}/mcp", headers=local.versed,
                             data={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params})
        assert code == 200 and "error" in json.loads(body)
    with socket.create_connection(("127.0.0.1", local.port), timeout=3) as sock:
        sock.sendall(b"POST /v1/list_claims HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: -1\r\n\r\n")
        assert sock.recv(64).startswith(b"HTTP/1.1 4")


def test_one_bad_line_does_not_end_the_stdio_server(tmp_path):
    out = io.StringIO()
    serve_mcp_stdio(tmp_path / "r.db", inp=io.StringIO('not json\n{"jsonrpc":"2.0","id":7,"method":"tools/list"}\n'), out=out)
    replies = [json.loads(line) for line in out.getvalue().splitlines()]
    assert replies[0]["error"]["code"] == -32700 and replies[1]["id"] == 7


# ── Decided by Bilal on 10 Dec 2026 ──

def test_an_app_cannot_replace_the_source_another_app_saved(local):
    claim_id = propose(local, local.versed)["claim_id"]
    call(f"{local.base}/review/act", headers=local.page(), data=f"claim_id={claim_id}&decision=confirmed".encode())
    code, body, _ = call(f"{local.base}/v1/propose_claim", headers=local.other, data={
        "source_id": "chat-1", "source_text": "Nobody should ever claim that I can meet Friday this week. I can't.",
        "quote": "I can't", "label": "x"})
    assert code == 403 and "saved by someone else" in body
    assert Store(local.db).get_source("chat-1").text == FRIDAY
    propose(local, local.other, quote="Friday")  # the same text is welcome: both apps may quote it


def test_an_app_cannot_replace_a_source_saved_outside_the_server(local):
    Store(local.db).add_source(Source(id="talk:1", kind="transcript", text=FRIDAY))
    code, _, _ = call(f"{local.base}/v1/propose_claim", headers=local.other, data={
        "source_id": "talk:1", "source_text": "Other words.", "quote": "Other words.", "label": "x"})
    assert code == 403 and Store(local.db).get_source("talk:1").text == FRIDAY


def test_an_app_may_still_extend_its_own_source(local):
    propose(local, local.versed)
    longer = FRIDAY + " Next week I am away."
    propose(local, local.versed, source_text=longer, quote="Next week I am away.")
    assert Store(local.db).get_source("chat-1").text == longer


def test_arabic_with_and_without_tashkeel_is_the_same_words():
    vowelled, plain = "قَالَ الكِتَابُ مُفِيدٌ جِدًّا", "قال الكتاب مفيد جدا"
    assert cut(vowelled, plain) == ("normalised", [vowelled])
    assert cut(plain, vowelled) == ("normalised", [plain])
    assert cut("إلى الأمام", "الى الامام")[0] != "normalised", "hamza is a letter, not tashkeel"
    assert cut("Il est fermé.", "il est ferme")[0] != "normalised", "an accent is not tashkeel"


def test_a_withdrawn_claim_stays_withdrawn_until_the_person_reviews_again(tmp_path):
    store, _, guess = friday_store(tmp_path)
    store.review(guess.id, who="bilal", role="person", decision="confirmed")
    store.set_use(guess.id, "public", who="bilal")
    store.withdraw_use(guess.id, who="bilal")
    for scope in ("public", "private"):
        with pytest.raises(ValueError, match="withdrawn"):
            store.set_use(guess.id, scope, who="some-app")
    assert store.list_claims() == []
    store.review(guess.id, who="bilal", role="person", decision="confirmed")
    back = store.list_claims()
    assert [c.claim.id for c in back] == [guess.id] and back[0].use_scope == "private", "back, and not public again by itself"
    store.set_use(guess.id, "public", who="bilal")


def test_an_app_reads_other_apps_encounters_only_when_the_person_approved_it(local, tmp_path):
    local.tool("record_encounter", {"who": "bilal", "thing": "book:private-diary"}, local.versed)
    assert "private-diary" not in json.dumps(local.tool("say_aloud", {"who": "bilal"}, local.other))
    assert "private-diary" in json.dumps(local.tool("say_aloud", {"who": "bilal"}, local.versed)), "its own are always shown"
    approved = {"Authorization": f"Bearer {add_app(tmp_path / 'home', 'approved-app', encounters=True)}"}
    assert "private-diary" in json.dumps(local.tool("say_aloud", {"who": "bilal"}, approved))


def test_a_confirmed_claim_with_no_quote_stands_but_never_leaves_private(tmp_path):
    # Bilal, 13 Dec 2026: keep claims he confirms. His yes is the source; the claim still cannot be shared wider.
    store = Store(tmp_path / "r.db")
    claim = store.add_claim(Claim(label="diet.vegetarian", wording="Bilal is vegetarian"))
    assert store.list_claims() == [], "it does not stand before he says yes"
    store.review(claim.id, who="bilal", role="person", decision="confirmed")
    assert [c.standing_wording for c in store.list_claims()] == ["Bilal is vegetarian"]
    with pytest.raises(ValueError, match="without quote"):
        store.set_use(claim.id, "public", who="bilal")


def test_a_review_sheet_opens_safely_in_excel_and_comes_back(tmp_path):
    store = Store(tmp_path / "r.db")
    store.add_source(Source(id="a", text="قال: هذا كتابٌ مفيدٌ، نعم\n- I can meet Friday this week."))
    formula = store.add_claim(Claim(id="-risky", label="كتاب", quotes=[store.cut_quote("a", "هذا كتابٌ مفيدٌ").quotes[0].id],
                                    wording='=HYPERLINK("http://example.org","click")'))
    store.add_claim(Claim(label="b", quotes=[store.cut_quote("a", "- I can meet Friday this week.").quotes[0].id]))
    store.export_review_sheet(tmp_path / "sheet.csv")
    raw = (tmp_path / "sheet.csv").read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf"), "the mark that tells Excel this is UTF-8, so Arabic shows as Arabic"
    with (tmp_path / "sheet.csv").open(newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    assert rows[0]["quote_text"] == "هذا كتابٌ مفيدٌ"
    for row in rows:
        assert not any(str(cell)[:1] in "=+-@" for cell in row.values() if cell), row
    rows[0]["decision"] = "confirmed"
    write_sheet(tmp_path / "back.csv", rows, encoding="utf-8-sig", delimiter=";")
    assert store.import_review_sheet(tmp_path / "back.csv", who="noor", role="researcher") == 1
    assert store.resolve_claim(formula.id).state == "confirmed"


def test_near_search_never_runs_past_the_source():
    """A long, scrambled quote against a short source once widened the span past the last word."""
    import random
    from sourced_core import Source
    from sourced_core.check import check_quote

    src = Source(id="s", kind="chat", text="What would I regret more in ten years?")
    res = check_quote(src, "Here Here more own My have I the own more more")
    assert res.outcome in ("near", "not_found")
    for q in res.quotes:
        assert src.text[q.start_char:q.end_char] == q.text

    texts = ["What would I regret more in ten years?",
             "My mother is in Cairo and the job is steady. Here I have my own thing, but it doesn't pay yet."]
    words = " ".join(texts).replace("?", "").replace(".", "").replace(",", "").split() + ["regret", "more", "x"]
    rng = random.Random(7)
    for _ in range(20000):
        src = Source(id="s", kind="chat", text=rng.choice(texts))
        res = check_quote(src, " ".join(rng.choice(words) for _ in range(rng.randint(1, 14))))
        for q in res.quotes:
            assert 0 <= q.start_char < q.end_char <= len(src.text)
            assert src.text[q.start_char:q.end_char] == q.text
