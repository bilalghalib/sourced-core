"""Command-line entrypoint for `sourced-core`."""

from __future__ import annotations

import argparse
import json
import pathlib
from collections import Counter
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from .check import _hydrate_char_timings
from .models import Claim, Source, WordTiming
from .store import Store


def _load_timed_source(source_id: str, transcript_path: pathlib.Path, origin: str = "") -> Source:
    data = json.loads(transcript_path.read_text(encoding="utf-8"))
    timings: list[WordTiming] = []
    if isinstance(data.get("words"), list) and data["words"]:
        timings = [
            WordTiming(text=str(w["text"]), start_sec=float(w["start"]) / 1000.0, end_sec=float(w["end"]) / 1000.0)
            for w in data["words"]
        ]
        full_text = str(data.get("text") or " ".join(w["text"] for w in data["words"]))
    elif isinstance(data.get("segments"), list) and data["segments"]:
        parts, cursor = [], 0
        for seg in data["segments"]:
            seg_txt = str(seg.get("text") or "").strip()
            if not seg_txt:
                continue
            if parts:
                cursor += 1
            start_c, end_c = cursor, cursor + len(seg_txt)
            parts.append(seg_txt)
            cursor = end_c
            timings.append(WordTiming(
                text=seg_txt, start_sec=float(seg.get("start") or 0.0),
                end_sec=float(seg.get("end") or 0.0), char_start=start_c, char_end=end_c,
            ))
        full_text = str(data.get("text") or "").strip() or " ".join(parts)
    else:
        full_text = str(data.get("text") or "")
    return Source(
        id=source_id, kind="transcript", text=full_text,
        origin=origin or str(data.get("audio_url") or transcript_path.name), timings=timings,
    )


def _reference_first_word_sec(timed_spans: list[tuple[int, int, float, float, bool]], start_char: int) -> float | None:
    for c0, c1, t0, t1, is_seg in timed_spans:
        if c1 > start_char:
            return t0 + (t1 - t0) * max(0.0, (start_char - c0) / max(1, c1 - c0)) if is_seg else t0
    return None


def cmd_ingest_transcript(args: argparse.Namespace) -> int:
    store = Store(args.db)
    src = _load_timed_source(args.source_id, pathlib.Path(args.transcript), origin=args.origin or "")
    store.add_source(src)
    timed_spans = _hydrate_char_timings(src)
    outcomes: Counter[str] = Counter()
    drift_over_2s = 0
    drift_over_half_s_after = 0

    if args.quotes_export:
        rows = json.loads(pathlib.Path(args.quotes_export).read_text(encoding="utf-8"))
        if isinstance(rows, dict):
            rows = rows.get("quotes") or []
        for idx, row in enumerate(rows):
            proposed = str(row.get("quote_text") or row.get("quote") or "").strip()
            res = store.cut_quote(src.id, proposed)
            outcomes[res.outcome] += 1
            if not res.quotes:
                continue
            first_q = res.quotes[0]
            ref_sec = _reference_first_word_sec(timed_spans, first_q.start_char)
            old_start = row.get("start_sec")
            if old_start is not None and ref_sec is not None and abs(float(old_start) - ref_sec) > 2.0:
                drift_over_2s += 1
            for q in res.quotes:
                q_ref = _reference_first_word_sec(timed_spans, q.start_char)
                if q.start_sec is not None and q_ref is not None and abs(q.start_sec - q_ref) > 0.5:
                    drift_over_half_s_after += 1

            label = str(row.get("theme") or row.get("label") or "transcript.excerpt").strip().lower().replace(" ", "_")
            conf = float(row.get("confidence") or 0.8)
            conf = conf / 100.0 if conf > 1.0 else conf
            store.add_claim(Claim(
                id=f"{src.id}_c{idx+1:03d}", label=label, polarity="affirms",
                quotes=[q.id for q in res.quotes], confidence=min(max(conf, 0.0), 1.0),
                reason=str(row.get("reasoning") or ""), judge="imported_export",
            ))
            speaker_role = str(row.get("speaker_role") or row.get("speaker_name") or "").strip()
            if speaker_role:
                spk_conf = float(row.get("speaker_confidence") or 0.7)
                spk_conf = spk_conf / 100.0 if spk_conf > 1.0 else spk_conf
                for q in res.quotes:
                    store.add_speaker_claim(q.id, speaker_role, label="speaker.role", confidence=min(max(spk_conf, 0.0), 1.0), judge="imported_diarizer")

    near_count = store.export_review_sheet(args.review_out, near_only=args.near_only) if args.review_out else 0
    print(json.dumps({
        "db": str(store.path), "source_id": src.id, "source_sha256": src.sha256,
        "timed_units": len(src.timings), "outcomes": dict(outcomes),
        "old_timestamps_over_2s_off": drift_over_2s,
        "cut_timestamps_over_0_5s_off": drift_over_half_s_after,
        "review_sheet_rows": near_count,
    }, indent=2))
    store.close()
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    store = Store(args.db)
    n_src = store.conn.execute("SELECT COUNT(*) FROM sources").fetchone()[0]
    q_kinds = dict(store.conn.execute("SELECT match_kind, COUNT(*) FROM quotes GROUP BY match_kind").fetchall())
    states = Counter(store.resolve_claim(r["id"]).state for r in store.conn.execute("SELECT id FROM claims").fetchall())
    print(json.dumps({
        "db": str(store.path), "sources": n_src, "quotes_by_match_kind": q_kinds,
        "claims_by_state": dict(states), "counts_by_label": store.counts_by_label(confirmed_only=False),
        "confirmed_counts_by_label": store.counts_by_label(confirmed_only=True),
    }, indent=2))
    store.close()
    return 0


def cmd_review(args: argparse.Namespace) -> int:
    store = Store(args.db)
    rev = store.review(args.claim_id, who=args.who, role=args.role, decision=args.decision, corrected_value=args.corrected_value)
    sc = store.resolve_claim(args.claim_id)
    print(json.dumps({
        "review_id": rev.id, "claim_id": sc.claim.id, "state": sc.state,
        "standing_label": sc.standing_label, "standing_wording": sc.standing_wording,
        "history_len": len(store.list_reviews(sc.claim.id)),
    }, indent=2))
    store.close()
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    store = Store(args.db)
    out = []
    for sc in store.list_claims(quote_id=args.quote_id or "", include_guessed=True)[: args.limit]:
        q = sc.resolved_quotes[0] if sc.resolved_quotes else None
        src = store.get_source(q.source) if q else None
        sep = "&" if (src and "?" in src.origin) else "?"
        link = f"{src.origin}{sep}t={int(round(q.start_sec))}s" if (src and src.origin and q and q.start_sec is not None) else ""
        spk = store.speaker_for_quote(q.id) if q else None
        out.append({
            "claim_id": sc.claim.id, "label": sc.standing_label, "state": sc.state, "wording": sc.standing_wording,
            "stale": sc.stale, "quote_id": q.id if q else None, "quote_text": q.text if q else None,
            "start_sec": q.start_sec if q else None, "end_sec": q.end_sec if q else None, "audio_link": link,
            "speaker": spk.standing_wording if spk else None, "speaker_state": spk.state if spk else None,
            "speaker_claim_id": spk.claim.id if spk else None,
        })
    print(json.dumps(out, indent=2))
    store.close()
    return 0


def cmd_sheet(args: argparse.Namespace) -> int:
    store = Store(args.db)
    if args.action == "export":
        print(json.dumps({"exported_rows": store.export_review_sheet(args.path, near_only=args.near_only), "path": args.path}))
    else:
        print(json.dumps({"imported_reviews": store.import_review_sheet(args.path, who=args.who, role=args.role), "path": args.path}))
    store.close()
    return 0


def cmd_try(args: argparse.Namespace) -> int:
    from .judges import JudgeStats, make_cascade_judge, make_keyword_judge, make_numbered_llm_judge
    from .settings import load_frame
    from .try_eval import evaluate_judges, format_try_table, load_eval_jsonl

    rows, inferred_frame = load_eval_jsonl(args.gold)
    frame = load_frame(args.frame) if args.frame else inferred_frame
    wanted = [j.strip().lower() for j in args.judges.split(",") if j.strip()]
    judges: dict = {}
    for name in wanted:
        if name in ("keyword", "local"):
            judges[name] = (make_keyword_judge(), None)
        elif name == "llm":
            st = JudgeStats()
            judges[f"llm ({args.llm_model})"] = (make_numbered_llm_judge(model=args.llm_model, stats=st), st)
        elif name == "cascade":
            st = JudgeStats()
            fast_fn = make_keyword_judge()
            llm_fn = make_numbered_llm_judge(model=args.llm_model, stats=st)
            judges["cascade"] = (make_cascade_judge(fast_fn, llm_fn, stats=st), st)
        else:
            raise SystemExit(f"Unknown judge {name!r}. Supported: keyword, local, llm, cascade.")

    table_rows = evaluate_judges(rows, frame, judges)
    if args.json:
        print(json.dumps([r.to_dict() for r in table_rows], indent=2))
    else:
        print(format_try_table(table_rows))
    return 0


def cmd_check_prompt(args: argparse.Namespace) -> int:
    if bool(args.read) != bool(args.intent) or (args.author and not args.intent):
        raise SystemExit("The comparison needs both --read and --intent. --author is optional for that step.")
    try:
        draft = args.prompt.read_text(encoding="utf-8")
        payload = {"draft": draft}
        stage = "read"
        if args.read:
            stage = "revise"
            payload.update(
                read=json.loads(args.read.read_text(encoding="utf-8")),
                intent=args.intent.read_text(encoding="utf-8"),
            )
            if args.author:
                payload["author"] = args.author
    except (OSError, ValueError) as exc:
        raise SystemExit(f"Could not read walkthrough input: {exc}") from exc

    url = f"{args.api_base.rstrip('/')}/v1/public/prompt-walkthrough/{stage}"
    request = Request(url, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
    try:
        with urlopen(request, timeout=120) as response:
            result = json.load(response)
    except HTTPError as exc:
        try:
            detail = json.load(exc).get("detail") or exc.reason
        except (ValueError, AttributeError):
            detail = exc.reason
        raise SystemExit(f"Walkthrough request failed (HTTP {exc.code}): {detail}") from exc
    except (OSError, ValueError) as exc:
        raise SystemExit(f"Could not read a walkthrough response from {url}: {exc}") from exc
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="sourced-core", description="Keep exact words, review claims, share one SQLite record.")
    sub = p.add_subparsers(dest="cmd", required=True)
    ing = sub.add_parser("ingest-transcript")
    for flag, req in (("--db", True), ("--source-id", True), ("--transcript", True), ("--quotes-export", False), ("--origin", False), ("--review-out", False)):
        ing.add_argument(flag, required=req, default="")
    ing.add_argument("--near-only", action="store_true")
    ing.set_defaults(func=cmd_ingest_transcript)

    st = sub.add_parser("status")
    st.add_argument("--db", required=True)
    st.set_defaults(func=cmd_status)

    rv = sub.add_parser("review")
    for flag in ("--db", "--claim-id", "--who", "--role", "--decision"):
        rv.add_argument(flag, required=True)
    rv.add_argument("--corrected-value", default=None)
    rv.set_defaults(func=cmd_review)

    sh = sub.add_parser("show")
    sh.add_argument("--db", required=True)
    sh.add_argument("--quote-id", default="")
    sh.add_argument("--limit", type=int, default=20)
    sh.set_defaults(func=cmd_show)

    csv_p = sub.add_parser("review-sheet")
    csv_p.add_argument("action", choices=("export", "import"))
    csv_p.add_argument("--db", required=True)
    csv_p.add_argument("--path", required=True)
    csv_p.add_argument("--near-only", action="store_true")
    csv_p.add_argument("--who", default="reviewer")
    csv_p.add_argument("--role", default="researcher")
    csv_p.set_defaults(func=cmd_sheet)

    tr = sub.add_parser("try", help="Benchmark candidate judges against a project eval.jsonl gold file.")
    tr.add_argument("--gold", required=True)
    tr.add_argument("--frame", default="")
    tr.add_argument("--judges", default="keyword")
    tr.add_argument("--llm-model", default="google/gemini-2.5-flash-lite")
    tr.add_argument("--json", action="store_true")
    tr.set_defaults(func=cmd_try)

    check = sub.add_parser("check-prompt", help="Run Studio's prompt walkthrough against a Sourced API.")
    check.add_argument("prompt", type=pathlib.Path, help="Draft system prompt (text file)")
    check.add_argument("--api-base", default="http://127.0.0.1:8000", help="Sourced API to send the draft to")
    check.add_argument("--read", type=pathlib.Path, help="JSON output from the initial cold read")
    check.add_argument("--intent", type=pathlib.Path, help="Author's intent (text file)")
    check.add_argument("--author", default="", help="Author name for the exported frame")
    check.set_defaults(func=cmd_check_prompt)

    mcp_p = sub.add_parser("mcp", help="Serve local stdio MCP tools over a shared sourced.db file.")
    mcp_p.add_argument("--db", required=True)
    mcp_p.add_argument("--frame", default="")
    mcp_p.set_defaults(func=lambda a: __import__("sourced_core.mcp_stdio", fromlist=["serve_mcp_stdio"]).serve_mcp_stdio(a.db, a.frame))
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
