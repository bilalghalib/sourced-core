"""Ingestion adapters turning ChatGPT/Claude exports and WhatsApp chats into `sourced-core` Sources.

Supports:
1. `chatgpt-exporter` directories (`conversation.json` + optional `EXTRACTION.json` quote verification)
2. Raw OpenAI `conversations.json` (`mapping` node tree)
3. Raw Anthropic Claude `conversations.json` (`chat_messages` list)
4. WhatsApp `_chat.txt` exports (iOS bracketed and Android dash formats)

All imported claims remain quarantined in `guessed` state and must pass `store.cut_quote` against
human-authored turns so an assistant's words are never silently attributed to the person.
"""

from __future__ import annotations

import json
import pathlib
import re
from typing import Any, Optional

from .models import Claim, MessageItem, Quote, Source
from .store import Store

HUMAN_ROLES = {"human", "user", "person"}

# Matches iOS `[03/12/2026, 14:22:10] Sender: body` and Android `12/3/26, 14:22 - Sender: body`
_WA_LINE_RE = re.compile(
    r"^[\u200e\u200f]*"
    r"(?:\[(?P<b_ts>\d{1,4}[/.\-]\d{1,2}[/.\-]\d{1,4},?\s+\d{1,2}:\d{2}(?::\d{2})?(?:\s*[APap][Mm])?)\]\s*"
    r"|(?P<d_ts>\d{1,4}[/.\-]\d{1,2}[/.\-]\d{1,4},?\s+\d{1,2}:\d{2}(?::\d{2})?(?:\s*[APap][Mm])?)\s*-\s*)"
    r"(?P<who>[^:\n]{1,80}):\s?(?P<body>.*)$"
)


def _extract_content_text(raw: Any) -> str:
    if isinstance(raw, str):
        return raw.strip()
    if isinstance(raw, dict):
        if isinstance(raw.get("parts"), list):
            return "\n".join(str(p) for p in raw["parts"] if isinstance(p, str) and p.strip()).strip()
        if isinstance(raw.get("text"), str):
            return raw["text"].strip()
    if isinstance(raw, list):
        chunks = []
        for item in raw:
            if isinstance(item, str) and item.strip():
                chunks.append(item.strip())
            elif isinstance(item, dict) and isinstance(item.get("text"), str) and item["text"].strip():
                chunks.append(item["text"].strip())
        return "\n".join(chunks).strip()
    return ""


def _linearize_openai_mapping(mapping: dict[str, Any], current_node: Optional[str] = None) -> list[dict[str, str]]:
    if not mapping:
        return []
    leaf = current_node if (current_node and current_node in mapping) else None
    if leaf is None:
        children_referenced = {c for node in mapping.values() for c in (node.get("children") or [])}
        leaves = [nid for nid in mapping if not (mapping[nid].get("children"))]
        leaf = leaves[-1] if leaves else next(iter(mapping.keys()))
        _ = children_referenced

    chain_ids: list[str] = []
    seen: set[str] = set()
    cur = leaf
    while cur and cur in mapping and cur not in seen:
        seen.add(cur)
        chain_ids.append(cur)
        cur = mapping[cur].get("parent")
    chain_ids.reverse()

    turns: list[dict[str, str]] = []
    for nid in chain_ids:
        msg = (mapping[nid] or {}).get("message")
        if not isinstance(msg, dict):
            continue
        role = str(((msg.get("author") or {}).get("role")) or "").lower()
        if role not in ("user", "human", "assistant"):
            continue
        txt = _extract_content_text(msg.get("content"))
        if txt:
            turns.append({"id": str(msg.get("id") or nid), "who": "human" if role in HUMAN_ROLES else "assistant", "text": txt})
    return turns


def parse_chat_conversation(data: dict[str, Any], *, fallback_id: str = "", origin: str = "") -> Optional[Source]:
    """Convert a ChatGPT, Claude, or `chatgpt-exporter` conversation dict into a `Source`."""
    conv_id = str(data.get("id") or data.get("uuid") or data.get("conversation_id") or fallback_id).strip()
    if not conv_id:
        return None

    turns: list[dict[str, str]] = []
    if isinstance(data.get("messages"), list):
        for idx, m in enumerate(data["messages"]):
            if not isinstance(m, dict):
                continue
            role = str(m.get("role") or m.get("sender") or "unknown").lower()
            who = "human" if role in HUMAN_ROLES else ("assistant" if role in ("assistant", "ai", "bot") else role)
            txt = _extract_content_text(m.get("content") if "content" in m else m.get("text"))
            if txt:
                turns.append({"id": str(m.get("id") or f"m_{idx}"), "who": who, "text": txt})
    elif isinstance(data.get("chat_messages"), list):
        for idx, m in enumerate(data["chat_messages"]):
            if not isinstance(m, dict):
                continue
            role = str(m.get("sender") or m.get("role") or "unknown").lower()
            who = "human" if role in HUMAN_ROLES else "assistant"
            txt = _extract_content_text(m.get("content") if m.get("content") else m.get("text"))
            if txt:
                turns.append({"id": str(m.get("uuid") or m.get("id") or f"m_{idx}"), "who": who, "text": txt})
    elif isinstance(data.get("mapping"), dict):
        turns = _linearize_openai_mapping(data["mapping"], data.get("current_node"))

    if not turns:
        return None

    return _build_chat_source(
        source_id=f"chat:{conv_id}" if not conv_id.startswith("chat:") else conv_id,
        turns=turns,
        origin=origin or str(data.get("source") or data.get("title") or ""),
    )


def _build_chat_source(source_id: str, turns: list[dict[str, str]], origin: str = "") -> Source:
    parts: list[str] = []
    messages: list[MessageItem] = []
    cursor = 0
    for idx, t in enumerate(turns):
        body = t["text"].strip()
        if not body:
            continue
        if parts:
            parts.append("\n\n")
            cursor += 2
        start_c = cursor
        end_c = start_c + len(body)
        parts.append(body)
        cursor = end_c
        messages.append(
            MessageItem(
                id=str(t.get("id") or f"m_{idx}"),
                who=str(t.get("who") or ""),
                text=body,
                char_start=start_c,
                char_end=end_c,
            )
        )
    full_text = "".join(parts)
    return Source(id=source_id, kind="chat", text=full_text, origin=origin, messages=messages)


def _quote_is_from_human(source: Source, quote: Quote) -> bool:
    if not source.messages:
        return True
    for m in source.messages:
        if m.char_start is not None and m.char_end is not None:
            if m.char_start <= quote.start_char and quote.end_char <= m.char_end:
                return m.who.lower() in HUMAN_ROLES
    return False


def ingest_extraction_claims(store: Store, source: Source, extraction: dict[str, Any]) -> dict[str, int]:
    """Verify quotes in a `chatgpt-exporter` EXTRACTION.json against `source` and create `guessed` claims."""
    candidates: list[tuple[str, str, str]] = []  # (label, wording, proposed_quote)

    for entry in extraction.get("commonplace_entries") or []:
        if not isinstance(entry, dict):
            continue
        content = entry.get("content") or {}
        tags = entry.get("tags") or {}
        domains = tags.get("domains") or []
        label = f"commonplace.{domains[0]}" if domains else "commonplace.entry"
        summary = str(content.get("summary") or "").strip()
        for bq in content.get("bilal_quotes") or []:
            q_str = bq.get("quote") if isinstance(bq, dict) else (bq if isinstance(bq, str) else "")
            if q_str and str(q_str).strip():
                candidates.append((label, summary, str(q_str).strip()))

    for bq in extraction.get("best_quotes") or []:
        if isinstance(bq, str) and bq.strip():
            candidates.append(("commonplace.quote", "", bq.strip()))
        elif isinstance(bq, dict) and str(bq.get("quote") or bq.get("text") or "").strip():
            q_str = str(bq.get("quote") or bq.get("text")).strip()
            ctx = str(bq.get("context") or bq.get("significance") or "").strip()
            candidates.append(("commonplace.quote", ctx, q_str))

    added = 0
    refused_not_found = 0
    refused_assistant_turn = 0
    for label, wording, prop_q in candidates:
        res = store.cut_quote(source.id, prop_q)
        if not res.quotes:
            refused_not_found += 1
            continue
        human_quotes = [q for q in res.quotes if _quote_is_from_human(source, q)]
        if not human_quotes:
            refused_assistant_turn += 1
            continue
        store.add_claim(
            Claim(
                label=label.lower().replace(" ", "_"),
                polarity="affirms",
                quotes=[q.id for q in human_quotes],
                wording=wording,
                judge="chatgpt_exporter_extraction",
            )
        )
        added += 1

    return {
        "claims_added": added,
        "refused_not_found": refused_not_found,
        "refused_assistant_turn": refused_assistant_turn,
    }


def ingest_chat_path(store: Store, path: str | pathlib.Path, *, limit: int = 0) -> dict[str, int]:
    """Ingest a conversation JSON file, a multi-conversation export array, or a `chatgpt-exporter` folder."""
    p = pathlib.Path(path)
    sources_added = 0
    claims_added = 0
    refused_quotes = 0

    if p.is_dir():
        # Either a single conversation directory or a parent directory of conversation subfolders
        conv_files = [p / "conversation.json"] if (p / "conversation.json").is_file() else sorted(p.glob("*/conversation.json"))
        if not conv_files:
            conv_files = [f for f in sorted(p.glob("*.json")) if f.name != "EXTRACTION.json"]
        for cf in conv_files:
            if limit and sources_added >= limit:
                break
            try:
                raw = json.loads(cf.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(raw, dict):
                continue
            src = parse_chat_conversation(raw, fallback_id=cf.parent.name if cf.name == "conversation.json" else cf.stem, origin=str(cf))
            if src is None:
                continue
            store.add_source(src)
            sources_added += 1
            ext_file = cf.parent / "EXTRACTION.json"
            if cf.name == "conversation.json" and ext_file.is_file():
                try:
                    ext_data = json.loads(ext_file.read_text(encoding="utf-8"))
                    if isinstance(ext_data, dict):
                        stats = ingest_extraction_claims(store, src, ext_data)
                        claims_added += stats["claims_added"]
                        refused_quotes += stats["refused_not_found"] + stats["refused_assistant_turn"]
                except (OSError, ValueError):
                    pass
    else:
        raw = json.loads(p.read_text(encoding="utf-8"))
        items = raw if isinstance(raw, list) else [raw]
        for idx, item in enumerate(items):
            if limit and sources_added >= limit:
                break
            if not isinstance(item, dict):
                continue
            src = parse_chat_conversation(item, fallback_id=f"{p.stem}_{idx}", origin=p.name)
            if src is not None:
                store.add_source(src)
                sources_added += 1

    return {
        "sources_added": sources_added,
        "claims_added": claims_added,
        "refused_quotes": refused_quotes,
    }


def parse_whatsapp_chat(raw_text: str, *, source_id: str, origin: str = "") -> Source:
    """Parse an exported WhatsApp `_chat.txt` transcript into a multi-message `Source`."""
    turns: list[dict[str, str]] = []
    for line in raw_text.splitlines():
        m = _WA_LINE_RE.match(line)
        if m:
            who = m.group("who").strip()
            body = m.group("body").strip("\u200e\u200f ")
            ts = (m.group("b_ts") or m.group("d_ts") or "").strip()
            if body:
                turns.append({"id": f"wa_{len(turns)+1}_{ts}".replace(" ", "_"), "who": who, "text": body})
        elif turns and line.strip():
            turns[-1]["text"] += "\n" + line.strip()

    if not turns:
        raise ValueError("No WhatsApp speaker messages found in text.")
    sid = source_id if source_id.startswith("whatsapp:") else f"whatsapp:{source_id}"
    return _build_chat_source(source_id=sid, turns=turns, origin=origin)


def ingest_whatsapp_file(
    store: Store,
    chat_path: str | pathlib.Path,
    *,
    source_id: str = "",
    origin: str = "",
) -> dict[str, Any]:
    p = pathlib.Path(chat_path)
    sid = source_id or p.parent.name or p.stem
    src = parse_whatsapp_chat(p.read_text(encoding="utf-8", errors="replace"), source_id=sid, origin=origin or str(p))
    store.add_source(src)
    speakers = sorted({m.who for m in src.messages if m.who})
    return {
        "source_id": src.id,
        "source_sha256": src.sha256,
        "message_count": len(src.messages),
        "speakers": speakers,
    }
