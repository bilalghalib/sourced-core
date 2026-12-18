// Runs tests/record_rule_cases.json, the file the Python store is also held to (tests/test_record_rule_cases.py).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { SourcedError, SourcedRecord, memoryStorage } from "../src/sourced-record.ts";

const file = JSON.parse(readFileSync(new URL("../../tests/record_rule_cases.json", import.meta.url), "utf8"));

function pick(got: Record<string, unknown>, step: Record<string, unknown>): void {
  for (const key of Object.keys(got)) if (key in step) assert.deepEqual(got[key], step[key], key);
}

for (const c of file.cases) {
  test(c.name, () => {
    let record = new SourcedRecord({ storage: memoryStorage() });
    const quotes: Record<string, string[]> = {};
    const quoteIds = (names: string[]) => names.flatMap((n) => quotes[n] ?? (n.startsWith("ghost") ? [n] : []));

    const run = (s: any): void => {
      switch (s.do) {
        case "add_source":
          record.addSource({ id: s.id, kind: s.kind, text: s.text, origin: s.origin, timings: s.timings, messages: s.messages });
          break;
        case "cut_quote": {
          const res = record.cutQuote(s.source, s.proposed);
          quotes[s.as] = res.quotes.map((q) => q.id);
          if ("outcome" in s) assert.equal(res.outcome, s.outcome);
          if ("texts" in s) assert.deepEqual(res.quotes.map((q) => q.text), s.texts);
          if ("start_chars" in s) assert.deepEqual(res.quotes.map((q) => q.start_char), s.start_chars);
          break;
        }
        case "add_claim":
          record.addClaim({ id: s.id, label: s.label, polarity: s.polarity, wording: s.wording, quotes: quoteIds(s.quotes ?? []), cites: s.cites ?? [], judge: s.judge });
          break;
        case "review":
          record.review(s.claim, s.who ?? "bilal", s.role ?? "person", s.decision, s.corrected_value ?? null);
          break;
        case "set_use":
          record.setUse(s.claim, s.scope, s.who);
          break;
        case "withdraw_use":
          record.withdrawUse(s.claim, s.who);
          break;
        case "add_encounter": {
          const { do: _do, error: _error, ...enc } = s;
          record.addEncounter(enc);
          break;
        }
        case "export_import": {
          const data = JSON.parse(JSON.stringify(record.exportRecord()));
          record = SourcedRecord.fromRecord(data, { storage: memoryStorage() });
          break;
        }
        case "expect": {
          const sc = record.resolveClaim(s.claim);
          pick({ state: sc.state, wording: sc.standing_wording, label: sc.standing_label, stale: sc.stale, withdrawn: sc.withdrawn,
                 use_scope: sc.use_scope, quote_texts: sc.resolved_quotes.map((q) => q.text) }, s);
          break;
        }
        case "expect_lists":
          if ("standing" in s) assert.deepEqual(record.listClaims().map((x) => x.claim.id), s.standing, "standing");
          if ("pending" in s) assert.deepEqual(record.pendingReviews().map((x) => x.claim.id), s.pending, "pending");
          if ("stale" in s) assert.deepEqual(record.staleClaims().map((x) => x.claim.id), s.stale, "stale");
          break;
        case "expect_quote": {
          const q = record.getQuote(quotes[s.quote][0])!;
          pick({ start_char: q.start_char, end_char: q.end_char, before: q.before, after: q.after, message_id: q.message_id, start_sec: q.start_sec, end_sec: q.end_sec }, s);
          if ("in_source" in s) assert.equal(record.quoteInSource(q), s.in_source, "in_source");
          break;
        }
        case "expect_source": {
          const src = record.getSource(s.source)!;
          assert.equal(src.origin, s.origin);
          assert.deepEqual(src.messages.map((m) => m.id), s.message_ids);
          break;
        }
        case "expect_encounters": {
          const rows = record.listEncounters({ includeFaded: s.include_faded, now: s.now, app: s.app });
          assert.deepEqual(rows.map((r) => ({ id: r.encounter.id, pass_number: r.pass_number, is_first_sight: r.is_first_sight, gap_seconds: r.gap_seconds, faded: r.faded })), s.rows);
          break;
        }
        default:
          throw new Error(`unknown step ${s.do}`);
      }
    };

    c.steps.forEach((s: any, i: number) => {
      const where = `step ${i + 1} (${s.do})`;
      if (s.error) assert.throws(() => run(s), SourcedError, where);
      else {
        try {
          run(s);
        } catch (err) {
          (err as Error).message = `${where}: ${(err as Error).message}`;
          throw err;
        }
      }
    });
  });
}
