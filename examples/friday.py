"""Show how a correction in one tool changes what another tool reads."""

from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from sourced_core import Claim, Source, Store


def main():
    with TemporaryDirectory() as directory:
        path = Path(directory) / "record.db"
        with closing(Store(path)) as notes, closing(Store(path)) as calendar:
            source = notes.add_source(
                Source(id="chat-1", kind="chat", text="I can meet Friday this week.")
            )
            quote = notes.cut_quote(source.id, source.text).quotes[0]
            guess = notes.add_claim(
                Claim(label="availability", quotes=[quote.id], wording="Fridays work for me")
            )
            print("Source:", quote.text)
            print("Unreviewed guess:", guess.wording)
            assert calendar.list_claims() == []

            # Someone accepts the overbroad reading, then makes a plan based on it.
            notes.review(guess.id, who="Sam", role="person", decision="confirmed")
            plan = calendar.add_claim(
                Claim(label="plan.calendar", wording="Book Fridays", cites=[guess.id])
            )
            calendar.review(plan.id, who="Sam", role="person", decision="confirmed")
            assert plan.id in {c.claim.id for c in calendar.list_claims()}
            print("Plan before correction:", plan.wording)

            notes.review(
                guess.id, who="Sam", role="person", decision="corrected",
                corrected_value="This Friday only",
            )
            current = [c.standing_wording for c in calendar.list_claims()]
            stale = [c.standing_wording for c in calendar.stale_claims()]
            assert current == ["This Friday only"]
            assert stale == ["Book Fridays"]
            print("Current claim:", current[0])
            print("Stale plan:", stale[0])


if __name__ == "__main__":
    main()
