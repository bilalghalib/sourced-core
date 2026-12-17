# Privacy and trust boundaries

Sourced Core can run locally without a hosted account. That keeps Core's ordinary storage and quote-checking operations on the machine where they run. It does not automatically make every integration private, authenticate every review, or isolate applications that share a database.

This guide describes the public 0.4.0 implementation. It is not a security certification or a claim about a separately operated service.

## Which boundary are you using?

| Access path | Authority and limitations |
|---|---|
| Python `Store` or direct SQLite access | The caller is trusted with the database. It can read records and call review/use methods. Filesystem access can bypass application-level checks. |
| `sourced-core mcp` over stdio | The client launches a trusted local process. It can propose claims and record reviews. There is no independent per-app identity or human-authentication boundary in this adapter. |
| `sourced-core serve` over HTTP | App keys authenticate callers. Ordinary app keys cannot submit reviews; keys created with `--relay` can. Unreviewed app-tagged guesses are filtered by app. Reviewed claims are available to all authorized apps. An app cannot replace the text of a source another app saved, and it reads other apps' encounters only if its key was made with `--encounters`. |
| Browser quote-check demo | The TypeScript checker runs in the browser. The lifecycle panel replays generated Python results; it is not a running Python store or a test of app isolation. |
| `check-prompt` or a configured remote judge | Content is sent to the configured endpoint. That endpoint may send it onward to a model provider. Review that path separately from local storage. |

## What the library enforces

`cut_quote()` stores passages cut from the supplied source and records the kind of wording match. Default claim reads exclude unreviewed guesses, claims still in the `assumed` state, rejected or withdrawn records, and stale dependencies. A review can promote a claim without quote or citation provenance into a reviewed state; that still does not make it eligible for non-private reuse. Review and research views can explicitly request guesses and stale records.

Reviews accumulate through the API. A reviewed claim cannot be silently replaced with changed content through `add_claim()`. A correction is another review, and dependent claims can become stale when read. These checks help an application preserve the history of its reasoning; they do not prevent a process with database access from modifying the underlying file.

Setting `Use.scope` to `project` or `public` requires a confirmed or corrected, non-stale claim with quote or citation provenance. The method records a reuse decision; it does not send anything to a recipient or implement a recipient's access policy.

**`private` is not an app access-control list.** A confirmed private-scoped claim is still returned to other authorized HTTP apps. Choose separate databases, or implement an additional enforced disclosure layer, if one app must not see another app's reviewed records.

## Review attribution and human authority

`who`, `role`, and `device` make review attribution inspectable. A trusted library or stdio caller supplies those values. The existence of a review row does not independently prove who acted or that a human saw the original source.

The HTTP service separates the person's review-page token from ordinary app keys. A `--relay` app is explicitly trusted to pass reviews through, with its app name recorded in the role. The service does not verify the human interaction inside that app. Only grant relay authority to an integration you trust for that purpose.

Likewise, an encounter records an act such as reading, hearing, or keeping a pointer. It does not establish comprehension or agreement. A checked quotation establishes a relationship to stored text, not the truth of that text.

## Local files and the HTTP service

The store is a normal SQLite file. Core does not encrypt it or its backups. Direct database creation does not establish separate operating-system users or permissions for each app. Use appropriate filesystem and device protections for the sensitivity of the records.

The HTTP service defaults to `127.0.0.1:7687`. It checks allowed host names and checks the origin of review-page posts. Its supporting directory, normally `~/.sourced/`, contains app-key hashes, a review-page token, device attribution, and local discovery information. Keep keys, the token, and signed-in review links private.

The service records tool calls and review actions in a receipts table. Receipts make those actions inspectable; they do not cover every HTTP request or direct SQLite access, are not a tamper-proof ledger, and do not prove what a recipient did afterward. Record identifiers and encounter pointers can themselves reveal sensitive information.

Changing a bind address or adding an allowed host does not supply TLS, tenant isolation, a public identity system, or production hosting operations. This repository's default service is intended for a trusted local environment.

## Model calls are separate disclosures

The ordinary `Store`, quote checker, and `step()` do not require a model API. The Friday example and keyword judge can run without one.

`check-prompt` sends the draft to the selected Sourced API. Its comparison request also includes recorded replies, the intent text, and an optional author. A local API address does not establish that the API's model provider is local. `sourced-core serve` does not provide the prompt-walkthrough endpoints.

The supplied LLM judge sends numbered source sentences and label information to its configured provider. A cascade can invoke that judge after its first pass. A custom judge is application code and may have its own network or storage behavior. Select and document providers according to what the person has agreed to disclose.

## Withdrawal and copies

`withdraw_use()` records withdrawal, excludes the claim from default reads, and can invalidate dependents. It does not erase the source or historical reviews. It cannot recall data already sent to another application, remove a recipient's copies, or make a model forget prior input.

Source re-import keeps the latest source text and re-anchors surviving passages; it is not a full historical archive. Backups and archives need their own retention and deletion policy.

## Features not provided by Core today

- End-to-end encryption, key exchange, or encrypted device synchronization.
- Recipient-specific or purpose-specific grants for every read.
- Isolation between untrusted apps that can open the same database.
- Independent identity verification for a named review.
- Guaranteed deletion of records held by a recipient or provider.

These can be requirements for a future integration, but should not be implied by using Core. See [Core and hosting](core-and-hosting.md) for a proposed boundary between local records and an interoperable hosted service.
