"""`sourced-core serve`: three doors, a key per app, only the person reviews, every call leaves a receipt."""

import json
import sqlite3
import threading
import urllib.error
import urllib.request

import pytest

from sourced_core import Claim, Source, Store
from sourced_core.serve import add_app, build_server, revoke_app


@pytest.fixture()
def local(tmp_path):
    home = tmp_path / "home"
    httpd, token = build_server(tmp_path / "record.db", port=0, home=home, who="bilal")
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    class Local:
        base = f"http://127.0.0.1:{httpd.server_address[1]}"
        page_key = token
        db = tmp_path / "record.db"

        def __init__(self):
            self.home = home
            self.claude = {"Authorization": f"Bearer {add_app(home, 'claude')}"}
            self.cursive = {"Authorization": f"Bearer {add_app(home, 'cursive')}"}

        def receipts(self):
            conn = sqlite3.connect(str(self.db))
            rows = conn.execute("SELECT app, action, claims_json, ok FROM receipts ORDER BY seq").fetchall()
            conn.close()
            return [(a, act, json.loads(c), bool(ok)) for a, act, c, ok in rows]

        def sign_in(self):
            return call(f"{self.base}/review?key={self.page_key}")[2]["Set-Cookie"].split(";")[0]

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


FRIDAY = {"source_id": "chat-1", "source_text": "I can meet Friday this week.",
          "quote": "I can meet Friday this week.", "label": "availability", "wording": "Fridays work for me"}


def propose(local, headers, args=FRIDAY):
    code, body, _ = call(f"{local.base}/v1/propose_claim", headers=headers, data=args)
    assert code == 200, body
    return json.loads(body)


def test_card_is_open_and_names_the_three_doors(local):
    code, body, _ = call(f"{local.base}/.well-known/sourced.json")
    card = json.loads(body)
    assert code == 200 and set(card["doors"]) == {"mcp", "json", "review_page", "claim_link"}
    assert "propose_claim" in [t["name"] for t in card["tools"]]


def test_secrets_are_owner_only_and_app_keys_are_stored_as_hashes(local):
    for name in ("token", "apps.json", "device"):
        assert ((local.home / name).stat().st_mode & 0o777) == 0o600
    assert local.claude["Authorization"].split()[1] not in (local.home / "apps.json").read_text()


def test_every_door_but_the_card_needs_a_key(local):
    assert call(f"{local.base}/v1/list_claims", data={})[0] == 401
    assert call(f"{local.base}/v1/list_claims", data={}, headers={"Authorization": "Bearer wrong"})[0] == 401
    # The person's page key is not an app key.
    assert call(f"{local.base}/v1/list_claims", data={}, headers={"Authorization": f"Bearer {local.page_key}"})[0] == 401
    assert call(f"{local.base}/mcp", data={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})[0] == 401
    assert call(f"{local.base}/review")[0] == 401
    assert call(f"{local.base}/review?key=wrong")[0] == 403


def test_foreign_host_header_is_refused(local):
    assert call(f"{local.base}/v1/list_claims", data={}, headers={**local.claude, "Host": "evil.example"})[0] == 403


def test_a_guess_is_tagged_with_its_app_and_only_that_app_sees_it(local):
    made = propose(local, local.claude)
    assert made["state"] == "guessed" and made["review_url"].endswith("/claim/" + made["claim_id"])
    store = Store(local.db)
    assert store.get_claim(made["claim_id"]).judge == "app:claude"
    store.close()

    def seen(headers, tool, args):
        return json.loads(call(f"{local.base}/v1/{tool}", data=args, headers=headers)[1])

    assert seen(local.claude, "list_claims", {})["claims"] == []  # a guess is not known
    assert len(seen(local.claude, "list_claims", {"include_guessed": True})["claims"]) == 1
    assert seen(local.cursive, "list_claims", {"include_guessed": True})["claims"] == []
    assert len(seen(local.claude, "say_aloud", {})["questions"]) == 1
    other = seen(local.cursive, "say_aloud", {})
    assert other["questions"] == [] and not any("Fridays" in line for line in other["spoken_lines"])


def test_an_app_cannot_say_yes_for_the_person(local):
    claim_id = propose(local, local.claude)["claim_id"]
    review = {"claim_id": claim_id, "who": "bilal", "role": "person", "decision": "confirmed"}
    assert call(f"{local.base}/v1/record_review", data=review, headers=local.claude)[0] == 403
    rpc = {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "record_review", "arguments": review}}
    assert "error" in json.loads(call(f"{local.base}/mcp", data=rpc, headers=local.claude)[1])
    store = Store(local.db)
    assert store.resolve_claim(claim_id).state == "guessed"
    store.close()
    assert ("claude", "record_review", [claim_id], False) in local.receipts()


def test_a_relay_app_passes_on_the_answer_and_the_review_says_so(local):
    claim_id = propose(local, local.claude)["claim_id"]
    relay = {"Authorization": f"Bearer {add_app(local.home, 'ropeback', relay=True)}"}
    review = {"claim_id": claim_id, "who": "bilal", "role": "person", "decision": "confirmed"}
    assert call(f"{local.base}/v1/record_review", data=review, headers=relay)[0] == 200
    store = Store(local.db)
    last = store.list_reviews(claim_id)[-1]
    store.close()
    assert last.role == "person via ropeback" and last.device


def test_revoking_one_app_stops_that_app_and_no_other(local):
    revoke_app(local.home, "claude")
    assert call(f"{local.base}/v1/list_claims", data={}, headers=local.claude)[0] == 401
    assert call(f"{local.base}/v1/list_claims", data={}, headers=local.cursive)[0] == 200


def test_mcp_door_speaks_json_rpc(local):
    code, body, _ = call(f"{local.base}/mcp", headers=local.claude, data={"jsonrpc": "2.0", "id": 7, "method": "tools/list"})
    assert code == 200 and json.loads(body)["id"] == 7 and json.loads(body)["result"]["tools"]
    assert call(f"{local.base}/mcp", headers=local.claude, data={"jsonrpc": "2.0", "method": "notifications/initialized"})[0] == 202
    assert call(f"{local.base}/v1/no_such_tool", data={}, headers=local.claude)[0] == 404


def test_review_page_signs_in_once_then_records_the_persons_answer(local):
    claim_id = propose(local, local.claude)["claim_id"]
    code, _, headers = call(f"{local.base}/review?key={local.page_key}")
    assert code == 303 and headers["Location"] == "/review"
    assert "HttpOnly" in headers["Set-Cookie"] and "SameSite=Strict" in headers["Set-Cookie"]
    cookie = headers["Set-Cookie"].split(";")[0]

    code, page, _ = call(f"{local.base}/review", headers={"Cookie": cookie})
    assert code == 200 and "Fridays work for me" in page and "I can meet Friday this week." in page

    form = f"claim_id={claim_id}&decision=corrected&corrected_value=This+Friday+only".encode()
    act = f"{local.base}/review/act"
    # A post from another site's page, without the cookie, or with an app key instead, is refused.
    assert call(act, data=form, headers={"Cookie": cookie, "Origin": "http://evil.example"})[0] == 403
    assert call(act, data=form, headers={"Origin": local.base})[0] == 403
    assert call(act, data=form, headers={**local.claude, "Origin": local.base})[0] == 403

    assert call(act, data=form, headers={"Cookie": cookie, "Origin": local.base})[0] == 303
    store = Store(local.db)
    standing, review = store.resolve_claim(claim_id), store.list_reviews(claim_id)[-1]
    store.close()
    assert standing.state == "corrected" and standing.standing_wording == "This Friday only"
    assert (review.who, review.role) == ("bilal", "person") and review.device

    # The correction reaches a second app on its next read.
    claims = json.loads(call(f"{local.base}/v1/list_claims", data={}, headers=local.cursive)[1])["claims"]
    assert [c["wording"] for c in claims] == ["This Friday only"]

    assert "bilal (person) said corrected" in call(f"{local.base}/claim/{claim_id}", headers={"Cookie": cookie})[1]
    page = call(f"{local.base}/receipts", headers={"Cookie": cookie})[1]
    assert "claude" in page and "propose_claim" in page and "review:corrected" in page


def test_every_call_leaves_a_receipt(local):
    claim_id = propose(local, local.claude)["claim_id"]
    call(f"{local.base}/v1/list_claims", data={"include_guessed": True}, headers=local.claude)
    assert local.receipts() == [("claude", "propose_claim", [claim_id], True), ("claude", "list_claims", [claim_id], True)]


def test_page_escapes_what_a_model_wrote(local):
    propose(local, local.claude, {"source_id": "s", "source_text": "<script>alert(1)</script> hello there",
                                 "quote": "<script>alert(1)</script> hello there", "label": "x",
                                 "wording": "<img src=x onerror=alert(1)>"})
    page = call(f"{local.base}/review", headers={"Cookie": local.sign_in()})[1]
    assert "<script>alert" not in page and "<img src=x" not in page


def test_pages_let_the_browser_name_its_origin_on_review_posts(local):
    # "no-referrer" makes browsers send "Origin: null" on the form post, which the origin check would refuse.
    assert call(f"{local.base}/health")[2]["Referrer-Policy"] == "same-origin"


def test_a_reviewed_claim_cannot_be_rewritten(tmp_path):
    store = Store(tmp_path / "r.db", device="mac-1")
    store.add_source(Source(id="a", kind="chat", text="I like tea a lot."))
    quote = store.cut_quote("a", "I like tea a lot.").quotes[0]
    first = Claim(id="c1", label="taste", quotes=[quote.id], wording="likes tea")
    store.add_claim(first)
    store.add_claim(Claim(id="c1", label="taste", quotes=[quote.id], wording="likes tea a lot"))  # still a guess: may change
    store.review("c1", who="bilal", role="person", decision="confirmed")
    with pytest.raises(ValueError, match="reviewed"):
        store.add_claim(Claim(id="c1", label="taste", quotes=[quote.id], wording="HATES tea"))
    same = store.get_claim("c1")
    assert store.add_claim(same) == same  # saving the same claim again is harmless
    assert store.resolve_claim("c1").standing_wording == "likes tea a lot"
    assert store.list_reviews("c1")[0].device == "mac-1"
    store.close()


def test_an_older_record_gains_the_device_column(tmp_path):
    conn = sqlite3.connect(str(tmp_path / "old.db"))
    conn.executescript(
        "CREATE TABLE claims (id TEXT PRIMARY KEY, label TEXT NOT NULL, polarity TEXT NOT NULL, quotes_json TEXT NOT NULL DEFAULT '[]',"
        " wording TEXT NOT NULL DEFAULT '', cites_json TEXT NOT NULL DEFAULT '[]', unanticipated INTEGER NOT NULL DEFAULT 0,"
        " confidence REAL NOT NULL DEFAULT 0.0, reason TEXT NOT NULL DEFAULT '', judge TEXT NOT NULL DEFAULT '', made_at TEXT NOT NULL);"
        "CREATE TABLE reviews (seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT UNIQUE NOT NULL, claim TEXT NOT NULL, who TEXT NOT NULL,"
        " role TEXT NOT NULL, decision TEXT NOT NULL, corrected_value TEXT, made_at TEXT NOT NULL);"
        "INSERT INTO claims (id, label, polarity, made_at) VALUES ('c1', 'x', 'affirms', '2026-01-01T00:00:00+00:00');"
        "INSERT INTO reviews (id, claim, who, role, decision, made_at) VALUES ('r1', 'c1', 'b', 'person', 'confirmed', '2026-01-02T00:00:00+00:00');"
    )
    conn.commit()
    conn.close()
    store = Store(tmp_path / "old.db")
    assert store.list_reviews("c1")[0].device == ""
    store.close()
