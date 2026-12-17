// Helper for tests/test_js_record.py: lets the Python tests drive the JavaScript record from the command line.
//   node js/test/cross-cli.ts summarize < record.json   -> what stands in that record, and the record written back out
//   node js/test/cross-cli.ts make                      -> a record made in JavaScript
import { readFileSync } from "node:fs";
import { SourcedRecord } from "../src/sourced-record.ts";

function summary(record: SourcedRecord) {
  return {
    claims: record.allClaims().map((c) => ({
      id: c.claim.id, state: c.state, wording: c.standing_wording, label: c.standing_label, stale: c.stale,
      withdrawn: c.withdrawn, use_scope: c.use_scope, quotes: c.resolved_quotes.map((q) => [q.id, q.start_char, q.end_char, q.text]),
    })),
    standing: record.listClaims().map((c) => c.claim.id),
    stale: record.staleClaims().map((c) => c.claim.id),
    pending: record.pendingReviews().map((c) => c.claim.id),
  };
}

const mode = process.argv[2];
if (mode === "summarize") {
  const record = SourcedRecord.fromRecord(JSON.parse(readFileSync(0, "utf8")));
  process.stdout.write(JSON.stringify({ summary: summary(record), record: record.exportRecord() }));
} else if (mode === "make") {
  const record = new SourcedRecord({ device: "browser-test" });
  record.addSource({ id: "note", text: "Great news 😀 we shipped it today. قَالَ الْمُعَلِّمُ إِنَّ الصَّبْرَ مِفْتَاحُ الْفَرَجِ. I can meet Friday this week.", origin: "playground" });
  const shipped = record.cutQuote("note", "we shipped it today").quotes[0];
  const arabic = record.cutQuote("note", "قال المعلم إن الصبر مفتاح الفرج").quotes[0];
  const friday = record.cutQuote("note", "I can meet Friday this week.").quotes[0];
  record.addClaim({ id: "shipped", label: "status", quotes: [shipped.id], wording: "It shipped" });
  record.addClaim({ id: "patience", label: "saying", quotes: [arabic.id], wording: "Patience is the key to relief" });
  record.addClaim({ id: "guess", label: "availability", quotes: [friday.id], wording: "Fridays work for me" });
  record.review("shipped", "bilal", "person", "confirmed");
  record.review("guess", "bilal", "person", "confirmed");
  record.addClaim({ id: "plan", label: "plan.calendar", wording: "Book Fridays", cites: ["guess"] });
  record.review("plan", "bilal", "person", "confirmed");
  record.review("guess", "bilal", "person", "corrected", "This Friday only");
  record.setUse("shipped", "project", "bilal");
  record.withdrawUse("shipped", "bilal");
  record.addEncounter({ id: "e1", who: "bilal", app: "playground", thing: "note", act: "read", when: "2026-01-01T10:00:00+00:00" });
  process.stdout.write(JSON.stringify({ summary: summary(record), record: record.exportRecord() }));
} else {
  process.stderr.write("usage: cross-cli.ts summarize|make\n");
  process.exit(2);
}
