"""Always-on local server (`sourced-core serve`): one record, three doors, standard library only.

Door in    POST /mcp (MCP over HTTP) and POST /v1/<tool> (plain JSON), same tools as `sourced-core mcp`.
Door back  GET /review and GET /claim/<id>: the page where the person confirms, corrects or rejects.
Card       GET /.well-known/sourced.json: what this server can do and where its doors are.

Who may do what
- Each app has its own key (`sourced-core key add <app>`), sent as `Authorization: Bearer <key>`.
  An app may read what stands, propose guesses, and see its own unreviewed guesses. It may not review,
  unless the person added it with `--relay` to pass on answers they pressed inside that app.
- The person signs a browser in once with `sourced-core open`. Only that page records the person's reviews.
- Every call through a door leaves a receipt in the record: which app, what it did, which claims, when.
- Requests whose Host is not on the allow list are refused, so a web page cannot reach the record
  through DNS rebinding; the review page refuses posts that come from another site.
"""

from __future__ import annotations

import hashlib
import hmac
import html
import json
import os
import pathlib
import secrets
import socket
import sqlite3
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Optional
from urllib.parse import parse_qs, quote, unquote, urlsplit

from .mcp_stdio import MCP_TOOLS, handle_mcp_request
from .models import utc_now_iso
from .settings import Frame, load_frame
from .store import Store

DEFAULT_PORT = 7687
DEFAULT_HOME = pathlib.Path.home() / ".sourced"
COOKIE = "sourced_key"
MAX_BODY = 8 * 1024 * 1024
VERSION = "0.3.0"
REVIEW_PAGE = "review-page"

RECEIPTS_SQL = """
CREATE TABLE IF NOT EXISTS receipts (
    seq INTEGER PRIMARY KEY AUTOINCREMENT, app TEXT NOT NULL, action TEXT NOT NULL,
    claims_json TEXT NOT NULL DEFAULT '[]', ok INTEGER NOT NULL, note TEXT NOT NULL DEFAULT '', made_at TEXT NOT NULL
);
"""

PAGE_CSS = """
body{font:17px/1.5 -apple-system,system-ui,sans-serif;max-width:42rem;margin:0 auto;padding:1rem;color:#1b1b1b;background:#faf9f6}
h1{font-size:1.3rem} h2{font-size:1.05rem;margin-top:2rem}
.card{background:#fff;border:1px solid #ddd;border-radius:10px;padding:1rem;margin:1rem 0}
.label{font-size:.8rem;color:#666;letter-spacing:.03em}
blockquote{margin:.6rem 0;padding-left:.8rem;border-left:3px solid #c9b458;color:#333}
.state{font-size:.8rem;color:#666}
form{display:flex;flex-wrap:wrap;gap:.5rem;margin-top:.7rem}
button{font:inherit;padding:.5rem .9rem;border-radius:8px;border:1px solid #888;background:#fff;min-height:44px}
button.yes{background:#1b1b1b;color:#fff;border-color:#1b1b1b}
input[type=text]{font:inherit;flex:1 1 12rem;padding:.5rem;border:1px solid #aaa;border-radius:8px;min-height:44px;box-sizing:border-box}
a{color:#1b1b1b} li{margin:.3rem 0}
@media (prefers-color-scheme:dark){body{background:#161616;color:#eee}.card{background:#222;border-color:#444}
blockquote{color:#ddd}button{background:#222;color:#eee}button.yes{background:#eee;color:#111}a{color:#eee}
input[type=text]{background:#222;color:#eee;border-color:#555}.label,.state{color:#aaa}}
"""


# ── files in ~/.sourced: the person's page key, the device name, and the app keys ──

def _write_private(path: pathlib.Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)


def ensure_token(home: pathlib.Path) -> str:
    """The key that signs the person's browser in to the review page; created owner-only on first run."""
    path = home / "token"
    if path.exists() and path.read_text(encoding="utf-8").strip():
        return path.read_text(encoding="utf-8").strip()
    token = secrets.token_urlsafe(32)
    _write_private(path, token + "\n")
    return token


def ensure_device(home: pathlib.Path) -> str:
    """A stable name for this device, stamped on reviews made here."""
    path = home / "device"
    if path.exists() and path.read_text(encoding="utf-8").strip():
        return path.read_text(encoding="utf-8").strip()
    name = f"{socket.gethostname().split('.')[0] or 'device'}-{secrets.token_hex(3)}"
    _write_private(path, name + "\n")
    return name


def _hash_key(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def load_apps(home: pathlib.Path) -> dict[str, dict[str, Any]]:
    path = home / "apps.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def add_app(home: pathlib.Path, name: str, *, relay: bool = False, encounters: bool = False) -> str:
    """Give an app its own key. Returns the key once; only its hash is kept."""
    name = name.strip()
    if not name or not all(ch.isalnum() or ch in "-_." for ch in name) or name == REVIEW_PAGE:
        raise ValueError("An app name uses letters, digits, '-', '_' or '.'.")
    apps = load_apps(home)
    if name in apps and not apps[name].get("revoked_at"):
        raise ValueError(f"{name!r} already has a key. Revoke it first to give it a new one.")
    key = f"sk_{name}_{secrets.token_urlsafe(32)}"
    apps[name] = {"key_sha256": _hash_key(key), "relay": bool(relay), "encounters": bool(encounters), "made_at": utc_now_iso(), "revoked_at": None}
    _write_private(home / "apps.json", json.dumps(apps, indent=2))
    return key


def revoke_app(home: pathlib.Path, name: str) -> None:
    apps = load_apps(home)
    if name not in apps:
        raise KeyError(f"No app named {name!r}.")
    apps[name]["revoked_at"] = utc_now_iso()
    _write_private(home / "apps.json", json.dumps(apps, indent=2))


def app_for_key(home: pathlib.Path, key: str) -> Optional[tuple[str, dict[str, Any]]]:
    digest = _hash_key(key)
    for name, info in load_apps(home).items():
        if not info.get("revoked_at") and hmac.compare_digest(info.get("key_sha256", ""), digest):
            return name, info
    return None


def write_receipt(db_path: pathlib.Path, app: str, action: str, claims: list[str], ok: bool, note: str = "") -> None:
    conn = sqlite3.connect(str(db_path), timeout=5.0)
    try:
        conn.execute("INSERT INTO receipts (app, action, claims_json, ok, note, made_at) VALUES (?, ?, ?, ?, ?, ?)",
                     (app, action, json.dumps(claims), int(ok), note[:300], utc_now_iso()))
        conn.commit()
    finally:
        conn.close()


def _claim_ids(data: Any) -> list[str]:
    if not isinstance(data, dict):
        return []
    ids = [str(data["claim_id"])] if data.get("claim_id") else []
    for key in ("claims", "confirmed", "questions", "stale"):
        ids += [str(item["claim_id"]) for item in data.get(key) or [] if isinstance(item, dict) and item.get("claim_id")]
    return list(dict.fromkeys(ids))


def capability_card(base_url: str) -> dict[str, Any]:
    return {
        "name": "sourced-core",
        "version": VERSION,
        "what": "A person's own record on their own device: exact quotes, guesses, and the person's reviews. "
                "A guess is not known until the person says yes.",
        "auth": "Each app has its own key, sent as 'Authorization: Bearer <key>'. "
                "The person makes one with: sourced-core key add <app-name>",
        "rules": [
            "An app reads what stands and proposes guesses; it sees only its own unreviewed guesses.",
            "A source belongs to the app that saved it; another app cannot replace its text.",
            "An app sees the encounters it recorded; the person approves an app to read the rest.",
            "Only the person reviews, on the review page. Send them to a claim's review_url.",
            "Every call leaves a receipt the person can read.",
        ],
        "doors": {
            "mcp": f"{base_url}/mcp",
            "json": f"{base_url}/v1/{{tool}}",
            "review_page": f"{base_url}/review",
            "claim_link": f"{base_url}/claim/{{claim_id}}",
        },
        "tools": [{"name": t["name"], "description": t["description"]} for t in MCP_TOOLS],
    }


def _claim_card(sc: Any, *, actions: bool) -> str:
    e = html.escape
    quotes = "".join(f"<blockquote>{e(q.text)}</blockquote>" for q in sc.resolved_quotes)
    denies = sc.claim.polarity == "denies"
    wording = sc.standing_wording or (f"not {sc.standing_label}" if denies else sc.standing_label)
    out = [
        f'<div class="card" id="{e(sc.claim.id)}">',
        f'<div class="label">{e(sc.standing_label)}</div>',
        f'<div><a href="/claim/{quote(sc.claim.id)}">{e(wording)}</a></div>',
        quotes,
        f'<div class="state">{e(sc.state)}{" · denies " + e(sc.standing_label) if denies else ""}{" · stale" if sc.stale else ""}'
        f'{" · guessed by " + e(sc.claim.judge.removeprefix("app:")) if sc.claim.judge else ""}</div>',
    ]
    if actions:
        cid = e(sc.claim.id)
        out.append(
            f'<form method="post" action="/review/act"><input type="hidden" name="claim_id" value="{cid}">'
            '<button class="yes" name="decision" value="confirmed">Yes, that is right</button>'
            '<button name="decision" value="not_true">Not true</button>'
            '<input type="text" name="corrected_value" placeholder="Or say it in your words" aria-label="Correction">'
            '<button name="decision" value="corrected">Correct it</button></form>'
        )
    out.append("</div>")
    return "".join(out)


def _page(title: str, body: str) -> bytes:
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{html.escape(title)}</title><style>{PAGE_CSS}</style></head><body>{body}</body></html>"
    ).encode("utf-8")


def make_handler(*, db_path: pathlib.Path, home: pathlib.Path, frame: Optional[Frame], token: str, who: str,
                 device: str, allowed_hosts: set[str]):
    class Handler(BaseHTTPRequestHandler):
        server_version = "sourced-core/" + VERSION
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt: str, *args: Any) -> None:  # receipts are the log; keys never reach stderr
            pass

        # ── plumbing ──
        def _send(self, code: int, body: bytes, ctype: str, extra: Optional[dict[str, str]] = None) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "same-origin")  # "no-referrer" would hide the page's origin on its own posts
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, data: Any) -> None:
            self._send(code, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

        def _html(self, code: int, title: str, body: str) -> None:
            self._send(code, _page(title, body), "text/html; charset=utf-8")

        def _redirect(self, where: str, extra: Optional[dict[str, str]] = None) -> None:
            self._send(303, b"", "text/plain", {"Location": where, **(extra or {})})

        def _host_ok(self) -> bool:
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]").lower()
            return host in allowed_hosts

        def _app(self) -> Optional[tuple[str, dict[str, Any]]]:
            auth = self.headers.get("Authorization") or ""
            return app_for_key(home, auth[7:].strip()) if auth.startswith("Bearer ") else None

        def _cookie_ok(self) -> bool:
            jar = SimpleCookie(self.headers.get("Cookie") or "")
            return COOKIE in jar and hmac.compare_digest(jar[COOKIE].value, token)

        def _same_origin(self) -> bool:
            origin = self.headers.get("Origin")
            return bool(origin) and urlsplit(origin).netloc.lower() == (self.headers.get("Host") or "").lower()

        def _body(self) -> bytes:
            length = int(self.headers.get("Content-Length") or 0)
            if length < 0:
                raise ValueError("Content-Length cannot be negative.")
            if length > MAX_BODY:
                raise ValueError("Request body is too large.")
            return self.rfile.read(length) if length else b""

        def _base_url(self) -> str:
            scheme = "https" if self.headers.get("X-Forwarded-Proto") == "https" else "http"
            return f"{scheme}://{self.headers.get('Host')}"

        def _rpc(self, app: str, info: dict[str, Any], msg: dict[str, Any]) -> Optional[dict[str, Any]]:
            """Run one MCP message for an app and leave a receipt for every tool call."""
            store = Store(db_path, device=device)
            try:
                resp = handle_mcp_request(store, frame, msg, app=app, may_review=bool(info.get("relay")),
                                          may_read_encounters=bool(info.get("encounters")))
            finally:
                store.close()
            if msg.get("method") == "tools/call" and resp is not None:
                params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
                tool = str(params.get("name") or "")
                if "error" in resp:
                    asked = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
                    write_receipt(db_path, app, tool, [str(asked["claim_id"])] if asked.get("claim_id") else [],
                                  False, str(resp["error"].get("message", "")))
                else:
                    data = json.loads(resp["result"]["content"][0]["text"])
                    if isinstance(data, dict) and data.get("claim_id"):
                        data["review_url"] = f"{self._base_url()}/claim/{quote(str(data['claim_id']))}"
                        resp["result"]["content"][0]["text"] = json.dumps(data, ensure_ascii=False)
                    write_receipt(db_path, app, tool, _claim_ids(data), True)
            return resp

        # ── routes ──
        def do_GET(self) -> None:
            if not self._host_ok():
                return self._json(403, {"error": "This address is not allowed to reach the record."})
            url = urlsplit(self.path)
            path = url.path.rstrip("/") or "/"
            if path == "/health":
                return self._json(200, {"ok": True, "version": VERSION})
            if path in ("/.well-known/sourced.json", "/card"):
                return self._json(200, capability_card(self._base_url()))
            if path in ("/", "/review", "/receipts") or path.startswith("/claim/"):
                key = (parse_qs(url.query).get("key") or [""])[0]
                if key:
                    if not hmac.compare_digest(key, token):
                        return self._html(403, "Sourced", "<h1>That key is not right.</h1>")
                    secure = "; Secure" if self.headers.get("X-Forwarded-Proto") == "https" else ""
                    cookie = f"{COOKIE}={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age=31536000{secure}"
                    return self._redirect(path if path != "/" else "/review", {"Set-Cookie": cookie})
                if not self._cookie_ok():
                    return self._html(401, "Sourced", "<h1>This browser is not signed in to your record yet.</h1>"
                                      "<p>On the computer that holds the record, run <code>sourced-core open</code>. "
                                      "It opens this page with your key.</p>")
                if path.startswith("/claim/"):
                    return self._claim_page(unquote(path[len("/claim/"):]))
                if path == "/receipts":
                    return self._receipts_page()
                return self._review_page(parse_qs(url.query))
            if path == "/mcp":
                return self._send(405, b"", "text/plain", {"Allow": "POST"})
            return self._json(404, {"error": "Not found."})

        def do_POST(self) -> None:
            if not self._host_ok():
                return self._json(403, {"error": "This address is not allowed to reach the record."})
            path = urlsplit(self.path).path.rstrip("/")
            try:
                raw = self._body()
            except ValueError as exc:
                return self._json(413, {"error": str(exc)})

            if path == "/review/act":
                if not (self._cookie_ok() and self._same_origin()):
                    return self._json(403, {"error": "Reviews come only from the signed-in review page."})
                form = {k: v[0] for k, v in parse_qs(raw.decode("utf-8"), keep_blank_values=True).items()}
                claim_id, decision = form.get("claim_id", ""), form.get("decision", "")
                typed = (form.get("corrected_value") or "").strip()
                if typed and decision == "confirmed":
                    # Pressing Enter in the correction box sends the first button, "Yes, that is right".
                    # Words the person typed are a correction, not a yes to the guess above them.
                    decision = "corrected"
                store = Store(db_path, device=device)
                try:
                    store.review(claim_id, who=who, role="person", decision=decision,
                                 corrected_value=form.get("corrected_value") or None)
                except (KeyError, ValueError) as exc:
                    write_receipt(db_path, REVIEW_PAGE, f"review:{decision}", [claim_id], False, str(exc))
                    return self._html(400, "Sourced", f"<h1>{html.escape(str(exc))}</h1><p><a href='/review'>Back</a></p>")
                finally:
                    store.close()
                write_receipt(db_path, REVIEW_PAGE, f"review:{decision}", [claim_id], True)
                return self._redirect("/review?done=1")

            caller = self._app()
            if caller is None:
                return self._json(401, {"error": "Send this app's own key as 'Authorization: Bearer <key>'. "
                                                 "The person makes one with: sourced-core key add <app-name>"})
            app, info = caller
            try:
                msg = json.loads(raw.decode("utf-8") or "{}")
            except ValueError:
                return self._json(400, {"error": "The body is not JSON."})
            if not isinstance(msg, dict):
                return self._json(400, {"error": "Send one JSON object per request."})

            if path == "/mcp":
                resp = self._rpc(app, info, msg)
                return self._send(202, b"", "text/plain") if resp is None else self._json(200, resp)
            if path.startswith("/v1/"):
                resp = self._rpc(app, info, {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                             "params": {"name": path[len("/v1/"):], "arguments": msg}})
                if resp is None or "error" in resp:
                    err = (resp or {}).get("error") or {}
                    code = {-32601: 404, -32001: 403}.get(err.get("code"), 400)
                    return self._json(code, {"error": err.get("message", "Request failed.")})
                return self._json(200, json.loads(resp["result"]["content"][0]["text"]))
            return self._json(404, {"error": "Not found."})

        # ── pages ──
        def _review_page(self, query: dict[str, list[str]]) -> None:
            store = Store(db_path)
            try:
                waiting = [sc for sc in store.pending_reviews() if not sc.standing_label.startswith("speaker.")]
                stands = [sc for sc in store.list_claims() if not sc.standing_label.startswith("speaker.")]
            finally:
                store.close()
            shown = waiting[:25]
            body = ["<h1>Your record</h1>"]
            if query.get("done"):
                body.append("<p>Saved.</p>")
            body.append(f"<h2>Waiting for you ({len(waiting)})</h2>")
            body.append("".join(_claim_card(sc, actions=True) for sc in shown) or "<p>Nothing is waiting for you.</p>")
            if len(waiting) > len(shown):
                body.append(f"<p>{len(waiting) - len(shown)} more will show as you work through these.</p>")
            body.append(f"<h2>What stands ({len(stands)})</h2>")
            body.append("".join(_claim_card(sc, actions=False) for sc in stands[-50:][::-1]) or "<p>Nothing is confirmed yet.</p>")
            body.append("<p><a href='/receipts'>Who has used your record</a></p>")
            self._html(200, "Your record", "".join(body))

        def _claim_page(self, claim_id: str) -> None:
            store = Store(db_path)
            try:
                sc = store.resolve_claim(claim_id)
                reviews = store.list_reviews(claim_id)
            except KeyError:
                return self._html(404, "Sourced", "<h1>That claim is not in this record.</h1><p><a href='/review'>Back</a></p>")
            finally:
                store.close()
            e = html.escape
            history = "".join(
                f"<li>{e(r.when)}: {e(r.who)} ({e(r.role)}) said {e(r.decision)}"
                f"{': ' + e(r.corrected_value) if r.corrected_value else ''}</li>" for r in reviews
            )
            self._html(200, "Claim", f"<p><a href='/review'>Your record</a></p>{_claim_card(sc, actions=True)}"
                                     f"<h2>History</h2><ul>{history or '<li>No one has reviewed this yet.</li>'}</ul>")

        def _receipts_page(self) -> None:
            conn = sqlite3.connect(str(db_path), timeout=5.0)
            try:
                rows = conn.execute("SELECT app, action, claims_json, ok, note, made_at FROM receipts ORDER BY seq DESC LIMIT 100").fetchall()
            finally:
                conn.close()
            e = html.escape
            items = "".join(
                f"<li>{e(made)}: <strong>{e(app)}</strong> {e(action)}"
                f"{' on ' + str(len(json.loads(claims))) + ' claim(s)' if json.loads(claims) else ''}"
                f"{'' if ok else ' — refused: ' + e(note)}</li>" for app, action, claims, ok, note, made in rows
            )
            apps = "".join(
                f"<li><strong>{e(name)}</strong>: {'revoked' if info.get('revoked_at') else 'active'}"
                f"{', may pass on your answers' if info.get('relay') else ''}"
                f"{', may read what you met in other apps' if info.get('encounters') else ''}</li>" for name, info in load_apps(home).items()
            )
            self._html(200, "Receipts", "<p><a href='/review'>Your record</a></p><h1>Who has used your record</h1>"
                                        f"<h2>Apps with a key</h2><ul>{apps or '<li>No app has a key yet.</li>'}</ul>"
                                        f"<h2>Last 100 uses</h2><ul>{items or '<li>Nothing yet.</li>'}</ul>")

    return Handler


def build_server(
    db_path: str | pathlib.Path, *, host: str = "127.0.0.1", port: int = DEFAULT_PORT, frame_path: str = "",
    home: pathlib.Path = DEFAULT_HOME, who: str = "", allow_hosts: Optional[list[str]] = None,
) -> tuple[ThreadingHTTPServer, str]:
    db = pathlib.Path(db_path).expanduser()
    home = pathlib.Path(home).expanduser()
    device = ensure_device(home)
    store = Store(db, device=device)  # create the file and tables once, before any request
    store.conn.execute("PRAGMA journal_mode = WAL;")  # readers keep reading while the server writes
    store.conn.executescript(RECEIPTS_SQL)
    store.close()
    token = ensure_token(home)
    allowed = {"127.0.0.1", "localhost", "::1"} | {h.strip().lower() for h in (allow_hosts or []) if h.strip()}
    handler = make_handler(
        db_path=db, home=home, frame=load_frame(frame_path) if frame_path else None, token=token,
        who=who or os.environ.get("USER") or "person", device=device, allowed_hosts=allowed,
    )
    return ThreadingHTTPServer((host, port), handler), token


def serve_http(
    db_path: str | pathlib.Path, *, host: str = "127.0.0.1", port: int = DEFAULT_PORT, frame_path: str = "",
    home: pathlib.Path = DEFAULT_HOME, who: str = "", allow_hosts: Optional[list[str]] = None,
) -> int:
    home = pathlib.Path(home).expanduser()
    httpd, _ = build_server(db_path, host=host, port=port, frame_path=frame_path, home=home, who=who, allow_hosts=allow_hosts)
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    info = home / "local.json"  # how other apps on this device find the server
    info.write_text(json.dumps({"url": base, "card": f"{base}/.well-known/sourced.json", "pid": os.getpid(),
                                "db": str(pathlib.Path(db_path).expanduser())}, indent=2), encoding="utf-8")
    print(f"sourced-core is serving {db_path} at {base} (card: {base}/.well-known/sourced.json)", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
        info.unlink(missing_ok=True)
    return 0


def review_link(*, home: pathlib.Path = DEFAULT_HOME, base_url: str = "") -> str:
    """The link that signs a browser in to the review page."""
    if not base_url:
        info = home / "local.json"
        base_url = json.loads(info.read_text(encoding="utf-8"))["url"] if info.exists() else f"http://127.0.0.1:{DEFAULT_PORT}"
    return f"{base_url.rstrip('/')}/review?key={quote(ensure_token(home))}"
