"""A record made in Python reads the same in JavaScript, and a record made in JavaScript reads the same in Python."""

from __future__ import annotations

import json
import pathlib
import shutil
import subprocess

import pytest

from sourced_core import Claim, Encounter, Source, Store

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _node_runs_typescript() -> bool:
    node = shutil.which("node")
    if not node:
        return False
    probe = subprocess.run([node, "-e", "process.exit(Number(process.versions.node.split('.')[0]) >= 22 ? 0 : 1)"], capture_output=True)
    return probe.returncode == 0


pytestmark = pytest.mark.skipif(not _node_runs_typescript(), reason="needs Node 22 or newer")


def _js(mode: str, stdin: str = "") -> dict:
    done = subprocess.run(
        ["node", "--experimental-strip-types", "--no-warnings", "js/test/cross-cli.ts", mode],
        cwd=ROOT, input=stdin, capture_output=True, text=True, encoding="utf-8",
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def _summary(store: Store) -> dict:
    ids = [r["id"] for r in store.conn.execute("SELECT id FROM claims ORDER BY rowid ASC").fetchall()]
    resolved = [store.resolve_claim(i) for i in ids]
    return {
        "claims": [
            {"id": c.claim.id, "state": c.state, "wording": c.standing_wording, "label": c.standing_label, "stale": c.stale,
             "withdrawn": c.withdrawn, "use_scope": c.use_scope,
             "quotes": [[q.id, q.start_char, q.end_char, q.text] for q in c.resolved_quotes]}
            for c in resolved
        ],
        "standing": [c.claim.id for c in store.list_claims()],
        "stale": [c.claim.id for c in store.stale_claims()],
        "pending": [c.claim.id for c in store.pending_reviews()],
    }


def _without_export_time(data: dict) -> dict:
    return {k: v for k, v in data.items() if k != "exported_at"}


def test_a_python_record_reads_the_same_in_javascript(tmp_path: pathlib.Path) -> None:
    store = Store(tmp_path / "py.db", device="laptop")
    store.add_source(Source(id="note", kind="chat", origin="whatsapp:test",
                            text="Great news 😀 we shipped it today. قَالَ الْمُعَلِّمُ إِنَّ الصَّبْرَ مِفْتَاحُ الْفَرَجِ. I can meet Friday this week."))
    shipped = store.cut_quote("note", "we shipped it today").quotes[0]
    arabic = store.cut_quote("note", "قال المعلم إن الصبر مفتاح الفرج").quotes[0]
    friday = store.cut_quote("note", "I can meet Friday this week.").quotes[0]
    store.add_claim(Claim(id="shipped", label="status", quotes=[shipped.id], wording="It shipped"))
    store.add_claim(Claim(id="patience", label="saying", quotes=[arabic.id], wording="Patience is the key to relief"))
    store.add_claim(Claim(id="guess", label="availability", quotes=[friday.id], wording="Fridays work for me"))
    store.review("shipped", "bilal", "person", "confirmed")
    store.review("guess", "bilal", "person", "confirmed")
    store.add_claim(Claim(id="plan", label="plan.calendar", wording="Book Fridays", cites=["guess"]))
    store.review("plan", "bilal", "person", "confirmed")
    store.review("guess", "bilal", "person", "corrected", "This Friday only")
    store.set_use("shipped", "project", "bilal")
    store.withdraw_use("shipped", "bilal")
    store.add_encounter(Encounter(id="e1", who="bilal", app="playground", thing="note", act="read", when="2026-01-01T10:00:00+00:00"))

    exported = json.loads(json.dumps(store.export_record()))
    out = _js("summarize", json.dumps(exported))
    assert out["summary"] == _summary(store)
    assert out["summary"]["stale"] == ["plan"] and out["summary"]["pending"] == ["patience"]
    # JavaScript writes the record back out unchanged.
    assert _without_export_time(out["record"]) == _without_export_time(exported)


def test_a_javascript_record_reads_the_same_in_python(tmp_path: pathlib.Path) -> None:
    out = _js("make")
    store = Store(tmp_path / "from-js.db")
    counts = store.import_record(out["record"])
    assert counts == {"sources": 1, "quotes": 3, "claims": 4, "reviews": 4, "uses": 2, "encounters": 1}
    assert _summary(store) == out["summary"]
    assert _without_export_time(store.export_record()) == _without_export_time(out["record"])
    # The two libraries give a quote the same id: same source, same place, same words.
    shipped = store.cut_quote("note", "we shipped it today").quotes[0]
    assert [shipped.id, shipped.start_char, shipped.end_char, shipped.text] in _summary(store)["claims"][0]["quotes"]
    # The rules still hold on the Python side: the reviewed claim is frozen, and the withdrawal stands.
    with pytest.raises(ValueError):
        store.add_claim(Claim(id="guess", label="availability", wording="Any day works"))
    assert store.resolve_claim("shipped").withdrawn


def test_a_tampered_record_is_refused(tmp_path: pathlib.Path) -> None:
    record = _js("make")["record"]
    for change in (
        lambda d: d["sources"][0].update(text=d["sources"][0]["text"] + " And I never said this."),
        lambda d: d["reviews"].append({**d["reviews"][0], "id": "r_x", "claim": "nobody", "seq": 99}),
        lambda d: d["reviews"][0].update(decision="blessed"),
        lambda d: d["reviews"][0].update(decision="corrected", corrected_value=None),
        lambda d: d["reviews"][0].update(decision="corrected", corrected_value="   "),
        lambda d: d["reviews"][0].update(decision="confirmed", corrected_value="I did not agree"),
        lambda d: d["claims"][0].update(quotes=[], cites=[]),
        lambda d: d["claims"][0].update(quotes=["q_missing"]),
        lambda d: d.update(version=2),
    ):
        bad = json.loads(json.dumps(record))
        change(bad)
        with pytest.raises(ValueError):
            Store(tmp_path / f"bad-{id(change)}.db").import_record(bad)
        done = subprocess.run(
            ["node", "--experimental-strip-types", "--no-warnings", "js/test/cross-cli.ts", "summarize"],
            cwd=ROOT, input=json.dumps(bad), capture_output=True, text=True, encoding="utf-8",
        )
        assert done.returncode != 0 and "SourcedError" in done.stderr
