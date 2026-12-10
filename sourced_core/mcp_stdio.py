"""Zero-dependency local MCP stdio server (`sourced-core mcp --db record.db`).

Allows Claude Desktop, Cursor, Antigravity, or Open WebUI to share one local `sourced.db`
with Ropemate, Community AI, and CLI workflows—without any cloud server or Chrome plugin.
"""

from __future__ import annotations

import json
import pathlib
import sys
from typing import Any, Optional, TextIO

from .models import Claim, Encounter, ENCOUNTER_ACTS, ENCOUNTER_THING_KINDS, Source
from .settings import Frame, load_frame
from .store import Store

MCP_TOOLS = [
    {
        "name": "read_frame",
        "description": "Read the active frame's author, declared aim, default move, allowed redirects, and labels.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "list_claims",
        "description": "List confirmed, non-stale claims (or include pending guesses / stale plans).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "include_guessed": {"type": "boolean", "default": False},
                "include_stale": {"type": "boolean", "default": False},
            },
        },
    },
    {
        "name": "propose_claim",
        "description": "Cut an exact quote from source text and record a guessed claim (never confirmed until human review).",
        "inputSchema": {
            "type": "object",
            "required": ["source_id", "source_text", "quote", "label"],
            "properties": {
                "source_id": {"type": "string"},
                "source_text": {"type": "string"},
                "quote": {"type": "string"},
                "label": {"type": "string"},
                "wording": {"type": "string", "default": ""},
                "polarity": {"type": "string", "enum": ["affirms", "denies"], "default": "affirms"},
            },
        },
    },
    {
        "name": "record_review",
        "description": "Record a human's append-only decision (confirmed, corrected, not_true, wrong_goal) on a claim.",
        "inputSchema": {
            "type": "object",
            "required": ["claim_id", "who", "role", "decision"],
            "properties": {
                "claim_id": {"type": "string"},
                "who": {"type": "string"},
                "role": {"type": "string"},
                "decision": {"type": "string", "enum": ["confirmed", "corrected", "not_true", "wrong_goal"]},
                "corrected_value": {"type": "string"},
            },
        },
    },
    {
        "name": "record_encounter",
        "description": "Record that a person met a source or a re-presentation in an app (met is not known; source != representation).",
        "inputSchema": {
            "type": "object",
            "required": ["who", "thing"],
            "properties": {
                "who": {"type": "string"},
                "app": {"type": "string"},
                "thing": {"type": "string"},
                "thing_is": {"type": "string", "enum": list(ENCOUNTER_THING_KINDS), "default": "source"},
                "maker": {"type": "string", "default": ""},
                "beside": {"type": "string", "default": ""},
                "axis": {"type": "string", "default": ""},
                "act": {"type": "string", "enum": list(ENCOUNTER_ACTS), "default": "read"},
            },
        },
    },
    {
        "name": "say_aloud",
        "description": "Return a humble mirror of confirmed claims, unconfirmed candidate questions, encounters (first sight vs return, source vs re-presentation), and stale plans.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "who": {"type": "string", "default": ""},
                "label_prefix": {"type": "string", "default": ""},
            },
        },
    },
]


def handle_mcp_request(
    store: Store, frame: Optional[Frame], msg: dict[str, Any], *, app: str = "", may_review: bool = True,
    may_read_encounters: bool = True,
) -> Optional[dict[str, Any]]:
    """Answer one MCP message.

    `app` names the calling app when a server knows it: its guesses are tagged `app:<name>`, and it sees
    only its own unreviewed guesses. `may_review=False` refuses `record_review`: the person answers on
    their own review surface, not through an app. A source saved by one app cannot have its text replaced
    by another. `may_read_encounters=False` shows an app only the encounters it recorded itself: what a
    person met elsewhere is shared only with apps the person approved.
    """
    tag = f"app:{app}" if app else ""
    method = msg.get("method", "")
    req_id = msg.get("id")
    if req_id is None:
        return None  # JSON-RPC notification

    def _ok(result: Any) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "result": result}

    def _err(code: int, message: str) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}

    if method == "initialize":
        return _ok({
            "protocolVersion": "2024-11-05",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "sourced-core", "version": "0.3.0"},
        })
    if method == "tools/list":
        return _ok({"tools": MCP_TOOLS})
    if method == "tools/call":
        params = msg.get("params") or {}
        if not isinstance(params, dict) or not isinstance(params.get("arguments") or {}, dict):
            return _err(-32602, "'params' and 'arguments' must be JSON objects.")
        name = params.get("name")
        args = params.get("arguments") or {}
        try:
            if name == "read_frame":
                data = (frame or Frame()).model_dump()
            elif name == "list_claims":
                items = store.list_claims(
                    include_guessed=bool(args.get("include_guessed", False)),
                    include_stale=bool(args.get("include_stale", False)),
                )
                if tag:
                    items = [sc for sc in items if sc.state != "guessed" or sc.claim.judge == tag]
                data = {
                    "claims": [
                        {
                            "claim_id": sc.claim.id,
                            "label": sc.standing_label,
                            "wording": sc.standing_wording,
                            "polarity": sc.claim.polarity,
                            "state": sc.state,
                            "stale": sc.stale,
                            "quotes": [q.text for q in sc.resolved_quotes],
                        }
                        for sc in items
                    ],
                    "stale_count": len(store.stale_claims()),
                }
            elif name == "propose_claim":
                src = Source(id=str(args["source_id"]), kind="chat", text=str(args["source_text"]))
                known = store.get_source(src.id)
                if known is not None and known.sha256 != src.sha256 and tag and store.source_saved_by(src.id) != app:
                    return _err(-32001, f"Source {src.id!r} was saved by someone else and its text is different. "
                                        "Send the same text, or save yours under a source_id of your own.")
                if known is None or known.sha256 != src.sha256:
                    store.add_source(src, saved_by=app)  # the same words sent again leave the saved source as it is
                res = store.cut_quote(src.id, str(args["quote"]))
                if not res.quotes:
                    return _err(-32602, f"Quote not found in source_text (outcome={res.outcome})")
                c = store.add_claim(
                    Claim(
                        label=str(args["label"]),
                        polarity="denies" if args.get("polarity") == "denies" else "affirms",
                        quotes=[q.id for q in res.quotes],
                        wording=str(args.get("wording") or ""),
                        judge=tag or "mcp_client",
                    )
                )
                data = {"claim_id": c.id, "state": "guessed", "match_outcome": res.outcome, "cut_quotes": [q.text for q in res.quotes]}
            elif name == "record_review":
                if not may_review:
                    return _err(-32001, "Only the person can review a claim. Send them to the claim's review link.")
                rev = store.review(
                    str(args["claim_id"]),
                    who=str(args["who"]),
                    role=f"{args['role']} via {app}" if app else str(args["role"]),
                    decision=str(args["decision"]),
                    corrected_value=args.get("corrected_value"),
                )
                sc = store.resolve_claim(rev.claim)
                data = {"review_id": rev.id, "claim_id": rev.claim, "state": sc.state, "standing_wording": sc.standing_wording}
            elif name == "record_encounter":
                se = store.add_encounter(
                    Encounter(
                        who=str(args["who"]),
                        app=app or str(args["app"]),  # a server that knows the caller names it; an app cannot sign as another
                        thing=str(args["thing"]),
                        thing_is="representation" if args.get("thing_is") == "representation" else "source",
                        maker=str(args.get("maker") or ""),
                        beside=str(args.get("beside") or ""),
                        axis=str(args.get("axis") or ""),
                        act=str(args.get("act") or "read"),
                    )
                )
                data = se.model_dump()
            elif name == "say_aloud":
                mirror = store.say_aloud(
                    who=str(args.get("who") or ""),
                    label_prefix=str(args.get("label_prefix") or ""),
                    encounters_from_app="" if may_read_encounters else app,
                )
                data = mirror.model_dump()
                if tag:
                    hidden = [q for q in data["questions"] if (c := store.get_claim(q["claim_id"])) is None or c.judge != tag]
                    gone = {q["question"] for q in hidden}
                    data["questions"] = [q for q in data["questions"] if q not in hidden]
                    # A stale claim is shown only if it was reviewed or is this app's own guess.
                    kept_stale = []
                    for item in data["stale"]:
                        sc = store.resolve_claim(item["claim_id"])
                        if sc.state in ("guessed", "assumed") and sc.claim.judge != tag:
                            gone.add(f"Retired stale plan under {item['label']}: {item['statement']}.")
                        else:
                            kept_stale.append(item)
                    data["stale"] = kept_stale
                    data["spoken_lines"] = [line for line in data["spoken_lines"] if line not in gone]
            else:
                return _err(-32601, f"Unknown tool: {name!r}")
            return _ok({"content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}]})
        except Exception as exc:
            return _err(-32000, str(exc))

    return _err(-32601, f"Method not found: {method!r}")


def serve_mcp_stdio(db_path: str | pathlib.Path, frame_path: str = "", inp: TextIO = sys.stdin, out: TextIO = sys.stdout) -> int:
    store = Store(db_path)
    frame = load_frame(frame_path) if frame_path else None
    try:
        for line in inp:
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
                if not isinstance(msg, dict):
                    raise ValueError("not an object")
            except ValueError:  # one bad line must not end the server for every tool that shares it
                resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error: send one JSON object per line."}}
            else:
                resp = handle_mcp_request(store, frame, msg)
            if resp is not None:
                out.write(json.dumps(resp, ensure_ascii=False) + "\n")
                out.flush()
    finally:
        store.close()
    return 0
