"""Run tests/record_rule_cases.json against the Python store. The JavaScript library runs the same file."""

from __future__ import annotations

import json
import pathlib

import pytest

from sourced_core import Claim, Encounter, Source, Store
from sourced_core.models import MessageItem, WordTiming

CASES = json.loads((pathlib.Path(__file__).parent / "record_rule_cases.json").read_text(encoding="utf-8"))["cases"]


class Runner:
    def __init__(self, tmp_path: pathlib.Path) -> None:
        self.tmp_path = tmp_path
        self.count = 0
        self.store = Store(tmp_path / "record-0.db")
        self.quotes: dict[str, list[str]] = {}

    def quote_ids(self, names: list[str]) -> list[str]:
        return [qid for name in names for qid in self.quotes.get(name, [name] if name.startswith("ghost") else [])]

    def run(self, step: dict) -> None:
        if step.get("error"):
            with pytest.raises((ValueError, KeyError)):
                self.do(step)
        else:
            self.do(step)

    def do(self, s: dict) -> None:  # noqa: C901 - one branch per kind of step
        st, do = self.store, s["do"]
        if do == "add_source":
            st.add_source(Source(
                id=s["id"], kind=s.get("kind", "text"), text=s["text"], origin=s.get("origin", ""),
                timings=[WordTiming(**t) for t in s.get("timings", [])],
                messages=[MessageItem(**m) for m in s.get("messages", [])],
            ))
        elif do == "cut_quote":
            res = st.cut_quote(s["source"], s["proposed"])
            self.quotes[s["as"]] = [q.id for q in res.quotes]
            if "outcome" in s:
                assert res.outcome == s["outcome"]
            if "texts" in s:
                assert [q.text for q in res.quotes] == s["texts"]
            if "start_chars" in s:
                assert [q.start_char for q in res.quotes] == s["start_chars"]
        elif do == "add_claim":
            st.add_claim(Claim(
                id=s["id"], label=s["label"], polarity=s.get("polarity", "affirms"), wording=s.get("wording", ""),
                quotes=self.quote_ids(s.get("quotes", [])), cites=s.get("cites", []), judge=s.get("judge", ""),
            ))
        elif do == "review":
            st.review(s["claim"], s.get("who", "bilal"), s.get("role", "person"), s["decision"], s.get("corrected_value"))
        elif do == "set_use":
            st.set_use(s["claim"], s["scope"], s["who"])
        elif do == "withdraw_use":
            st.withdraw_use(s["claim"], s["who"])
        elif do == "add_encounter":
            st.add_encounter(Encounter(**{k: v for k, v in s.items() if k not in ("do", "error")}))
        elif do == "export_import":
            data = json.loads(json.dumps(st.export_record()))
            st.close()
            self.count += 1
            self.store = Store(self.tmp_path / f"record-{self.count}.db")
            self.store.import_record(data)
        elif do == "expect":
            sc = st.resolve_claim(s["claim"])
            got = {"state": sc.state, "wording": sc.standing_wording, "label": sc.standing_label, "stale": sc.stale,
                   "withdrawn": sc.withdrawn, "use_scope": sc.use_scope, "quote_texts": [q.text for q in sc.resolved_quotes]}
            for key in got:
                if key in s:
                    assert got[key] == s[key], key
        elif do == "expect_lists":
            if "standing" in s:
                assert [c.claim.id for c in st.list_claims()] == s["standing"]
            if "pending" in s:
                assert [c.claim.id for c in st.pending_reviews()] == s["pending"]
            if "stale" in s:
                assert [c.claim.id for c in st.stale_claims()] == s["stale"]
        elif do == "expect_quote":
            q = st.get_quote(self.quotes[s["quote"]][0])
            for key in ("start_char", "end_char", "before", "after", "message_id", "start_sec", "end_sec"):
                if key in s:
                    assert getattr(q, key) == s[key], key
            if "in_source" in s:
                assert st.quote_in_source(q) == s["in_source"]
        elif do == "expect_source":
            src = st.get_source(s["source"])
            assert src.origin == s["origin"]
            assert [m.id for m in src.messages] == s["message_ids"]
        elif do == "expect_encounters":
            rows = st.list_encounters(include_faded=s["include_faded"], now_iso=s["now"], app=s.get("app", ""))
            got = [{"id": r.encounter.id, "pass_number": r.pass_number, "is_first_sight": r.is_first_sight,
                    "gap_seconds": r.gap_seconds, "faded": r.faded} for r in rows]
            assert got == s["rows"]
        else:
            raise AssertionError(f"unknown step {do!r}")


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_record_rule_case(case: dict, tmp_path: pathlib.Path) -> None:
    runner = Runner(tmp_path)
    for i, step in enumerate(case["steps"]):
        try:
            runner.run(step)
        except AssertionError as err:
            raise AssertionError(f"step {i + 1} ({step['do']}): {err}") from err
    runner.store.close()
