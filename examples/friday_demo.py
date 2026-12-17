"""Run the Friday correction demo against the real sourced_core Store.

Run from the repository root after installing the package:
    python -m examples.friday_demo
    python -m examples.friday_demo --json
    python -m examples.friday_demo --write-web docs/demo-data.js

All content is fictional. Two Store handles share one temporary SQLite file.
No model, hosted service, user record, or network connection is used.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from sourced_core import Claim, Source, Store


def run_demo() -> dict:
    """Return reproducible, timestamp-free views of actual Core results."""
    snapshots = []
    original_words = "I can meet Friday this week."

    with TemporaryDirectory(prefix="sourced-friday-") as temporary:
        database = Path(temporary) / "demo.db"
        writer = Store(database, device="demo-writer")
        reader = Store(database, device="demo-reader")
        try:
            writer.add_source(Source(id="friday-chat", kind="chat", text=original_words))
            quote = writer.cut_quote("friday-chat", original_words).quotes[0]
            claim_ids: list[str] = []

            def record(stage: str, title: str, description: str, code: str, **extra) -> None:
                records = []
                for claim_id in claim_ids:
                    standing = reader.resolve_claim(claim_id)
                    records.append({
                        "id": standing.claim.id,
                        "label": standing.claim.label,
                        "original_wording": standing.claim.wording,
                        "wording": standing.standing_wording,
                        "state": standing.state,
                        "stale": standing.stale,
                        "withdrawn": standing.withdrawn,
                        "scope": standing.use_scope,
                        "quotes": [q.text for q in standing.resolved_quotes],
                        "cites": standing.claim.cites,
                        "reviews": [
                            {"who": r.who, "decision": r.decision,
                             "corrected_value": r.corrected_value}
                            for r in reader.list_reviews(claim_id)
                        ],
                    })
                snapshots.append({
                    "stage": stage,
                    "title": title,
                    "description": description,
                    "code": code,
                    "source_text": reader.get_source("friday-chat").text,
                    "original_quote": quote.text,
                    "records": records,
                    "default_read": [c.standing_wording for c in reader.list_claims()],
                    "stale_read": [c.standing_wording for c in reader.stale_claims()],
                    **extra,
                })

            record(
                "source", "Keep the original words",
                "A source and an exact quote are stored. No interpretation has been added.",
                'source = store.add_source(Source(\n    id="friday-chat", kind="chat",\n    text="I can meet Friday this week."\n))\nquote = store.cut_quote(source.id, source.text).quotes[0]',
            )

            guess = writer.add_claim(Claim(
                id="c_availability", label="availability", quotes=[quote.id],
                wording="Fridays work for me", judge="demo-model",
            ))
            claim_ids.append(guess.id)
            assert reader.list_claims() == [], "Unreviewed guesses must stay out of default reads."
            try:
                writer.set_use(guess.id, "project", who="demo-app")
            except ValueError as error:
                refused = str(error)
            else:
                raise AssertionError("An unreviewed guess must not be shared as project context.")
            record(
                "guess", "Keep the inference provisional",
                "The proposed interpretation overgeneralizes one Friday. It remains a guess, and Core refuses project use.",
                'guess = store.add_claim(Claim(\n    label="availability", quotes=[quote.id],\n    wording="Fridays work for me", judge="demo-model"\n))\nassert reader.list_claims() == []',
                refused_use=refused,
            )

            writer.review(guess.id, who="Mira", role="person", decision="confirmed")
            plan = writer.add_claim(Claim(
                id="c_friday_plan", label="plan.calendar",
                wording="Book a recurring Friday meeting", cites=[guess.id],
            ))
            claim_ids.append(plan.id)
            writer.review(plan.id, who="Mira", role="person", decision="confirmed")
            assert len(reader.list_claims()) == 2
            record(
                "confirmed", "A plan now depends on that reading",
                "In this fictional example, Mira confirms the interpretation and a dependent plan. Confirmation records her decision; it does not prove the interpretation true.",
                'store.review(guess.id, who="Mira", role="person",\n             decision="confirmed")\nplan = store.add_claim(Claim(\n    label="plan.calendar", cites=[guess.id],\n    wording="Book a recurring Friday meeting"\n))\nstore.review(plan.id, who="Mira", role="person",\n             decision="confirmed")',
            )

            writer.review(
                guess.id, who="Mira", role="person", decision="corrected",
                corrected_value="This Friday only",
            )
            assert [c.standing_wording for c in reader.list_claims()] == ["This Friday only"]
            assert [c.standing_wording for c in reader.stale_claims()] == ["Book a recurring Friday meeting"]
            assert len(reader.list_reviews(guess.id)) == 2
            record(
                "corrected", "Correct once. Retire the dependent plan.",
                "The next reader of the same record gets the corrected statement. The old plan remains inspectable as stale and disappears from default reads.",
                'store.review(guess.id, who="Mira", role="person",\n    decision="corrected", corrected_value="This Friday only")\n\n[c.standing_wording for c in reader.list_claims()]\n# ["This Friday only"]\n\n[c.standing_wording for c in reader.stale_claims()]\n# ["Book a recurring Friday meeting"]',
            )

            writer.add_source(Source(
                id="friday-chat", kind="chat", text="I can meet Thursday this week.",
            ))
            assert reader.list_claims() == []
            assert len(reader.stale_claims()) == 2
            assert reader.get_quote(quote.id).text == original_words
            record(
                "source_changed", "If the evidence changes, check again",
                "A transcript revision removes the original words. The quote record is retained, but its claim and the dependent plan are now stale. Core does not silently rewrite the quote.",
                'store.add_source(Source(\n    id="friday-chat", kind="chat",\n    text="I can meet Thursday this week."\n))\nassert reader.list_claims() == []\nassert len(reader.stale_claims()) == 2',
            )
        finally:
            reader.close()
            writer.close()

    return {
        "package": "sourced-core",
        "fixture_version": 1,
        "synthetic": True,
        "description": "Actual Store output from a fictional scenario; timestamps and random review IDs omitted for reproducibility.",
        "snapshots": snapshots,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="Print the recorded Core results as JSON.")
    parser.add_argument("--write-web", type=Path, help="Write the same results as a browser JavaScript module.")
    args = parser.parse_args()
    result = run_demo()
    serialized = json.dumps(result, indent=2, ensure_ascii=False)
    if args.write_web:
        args.write_web.parent.mkdir(parents=True, exist_ok=True)
        args.write_web.write_text(
            "// Generated by python -m examples.friday_demo --write-web docs/demo-data.js\n"
            "// Actual Core results; fictional inputs. Do not edit by hand.\n"
            f"export const demoData = {serialized};\n",
            encoding="utf-8",
        )
        print(f"Wrote {args.write_web}")
    elif args.json:
        print(serialized)
    else:
        print("Sourced Core: the Friday correction\n")
        for snapshot in result["snapshots"]:
            print(snapshot["title"])
            print(f"  Default read: {snapshot['default_read']}")
            print(f"  Stale:        {snapshot['stale_read']}")
        print("\nAll demo assertions passed. The temporary record has been removed.")


if __name__ == "__main__":
    main()
