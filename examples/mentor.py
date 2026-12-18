"""A fictional mentoring decision, with scripted guesses and reviews. No model calls."""

from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from sourced_core import Claim, Source, Store


def demonstrate(notes: Store, roster: Store) -> None:
    source = notes.add_source(Source(
        id="synthetic", kind="chat",
        text="I may leave Beirut this year. I could still mentor the team online. I speak Arabic.",
    ))

    def quote_id(text: str) -> str:
        result = notes.cut_quote(source.id, text)
        assert result.outcome == "exact"
        return result.quotes[0].id

    def accept(claim: Claim) -> None:
        notes.review(claim.id, who="demo", role="person", decision="confirmed")

    # The first sentence is quoted accurately. The interpretation misses the next one.
    part = quote_id("I may leave Beirut this year.")
    guess = notes.add_claim(Claim(
        label="availability", wording="No longer available to mentor",
        quotes=[part], judge="script",
    ))
    assert roster.list_claims() == []
    print("Source:", source.text)
    print("Mistaken interpretation:", guess.wording)
    accept(guess)  # Scripted reviewer mistake.

    # The roster decision relies on the guess. The invitation plan relies on that decision.
    decision = roster.add_claim(Claim(
        label="roster", wording="Remove from mentor pool", cites=[guess.id],
    ))
    accept(decision)
    plan = roster.add_claim(Claim(
        label="invitations", wording="Skip remote invitation", cites=[decision.id],
    ))
    accept(plan)

    language = notes.add_claim(Claim(
        label="language", wording="Speaks Arabic", quotes=[quote_id("I speak Arabic.")],
    ))
    accept(language)
    # Repeating the decision with only a source quote loses its dependency on the guess.
    copy = roster.add_claim(Claim(label="copy", wording=decision.wording, quotes=[part]))
    accept(copy)
    assert len(roster.list_claims()) == 5 and not roster.stale_claims()

    notes.review(
        guess.id, who="demo", role="person", decision="corrected",
        corrected_value="Open to mentoring online",
    )
    current = {c.claim.id: c.standing_wording for c in roster.list_claims()}
    stale = {c.claim.id: c.standing_wording for c in roster.stale_claims()}
    assert current == {
        guess.id: "Open to mentoring online",
        language.id: language.wording,
        copy.id: copy.wording,
    }
    assert stale == {decision.id: decision.wording, plan.id: plan.wording}
    assert roster.resolve_claim(guess.id).use_scope == "private"
    assert roster.get_quote(part).text == "I may leave Beirut this year."

    print("Correction:", current[guess.id])
    print("Stale (direct):", stale[decision.id])
    print("Stale (indirect):", stale[plan.id])
    print("Unchanged:", current[language.id])
    print("Still current (unlinked copy):", current[copy.id])


def main() -> None:
    with TemporaryDirectory() as directory:
        path = Path(directory) / "mentoring.db"
        with closing(Store(path)) as notes, closing(Store(path)) as roster:
            demonstrate(notes, roster)


if __name__ == "__main__":
    main()
