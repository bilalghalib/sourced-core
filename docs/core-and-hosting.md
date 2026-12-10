# Core, hosting, and applications

This guide separates what the public Core package implements today from a possible hosted integration. It does not promise a migration, synchronization protocol, or deployment that this repository does not provide.

## Four different things

| Name | Responsibility |
|---|---|
| **Sourced Core** | Reusable Python records, SQLite storage, quote checking, reviews, reuse events, encounters, and capability selection. The TypeScript module implements quote checking. |
| **A Core instance** | A particular database and the trusted processes that access it. It may be embedded in one app or shared by several trusted local apps. |
| **Hosted Sourced** | A separately operated service and implementation. Its accounts, storage, authorization, availability, and integrations require their own documented guarantees. It is not simply this package's local HTTP server running on a website. |
| **Studio or another application** | A human-facing interface for an activity. It may use Core or a service. A documentation and demo website explains the tools; it is not a data service. |

These are responsibilities, not a requirement to create four products or deployments.

## What travels through Core

1. A `Source` holds text and optional origin, timing, and message metadata.
2. A `Quote` identifies a passage cut from that source. Wording checks distinguish exact, normalized, stitched, near, and missing matches.
3. A `Claim` proposes an interpretation or cites other claims. Keeping a passage is different from endorsing an interpretation of it.
4. A `Review` records an attributed decision. `confirmed` records a review state; it does not certify external truth or independently authenticate the named reviewer.
5. A `Use` records a reuse scope or withdrawal. The scope is part of the record, not a recipient-specific read permission.
6. An `Encounter` records a person meeting a source or representation. It does not infer that the person knows, believes, or agrees with it.

Applications should keep the person's review visible and revisable. The model of a person must not become the person.

## Two local applications today

Two trusted processes can open the same SQLite path. A committed review in one is visible when the other reads. A later correction, rejection, withdrawal, or changed source can make dependent claims stale, and the default claim list excludes them.

This is shared local storage. It is not device synchronization or protection between mutually untrusted applications. Direct database access gives a process broad authority over the stored records. Separate databases provide a clearer boundary when applications must not share data.

The optional HTTP service adds authenticated app keys, review-page access, app filtering of unreviewed guesses, and call receipts. Reviewed claims are still shared across authorized apps. The [privacy guide](privacy.md) describes the exact boundary.

## Capability selection and endpoint routing

`step(frame, claims, capabilities)` is a pure policy selector. Its inputs describe available capabilities, an activity's declared aim, current claims, and an optional person-directed move. Its output names a capability and explains the basis for choosing it.

The host must then decide whether and how to execute that capability. Core's selector does not discover remote endpoints, authenticate their operators, issue disclosure grants, transmit evidence, or manage retries. The local service's capability card describes that service's available interface; it is not a federated registry.

It is reasonable for both local and hosted applications to reuse selection rules. Remote execution adds a separate boundary: the receiving endpoint must be authorized for the action and for each piece of data disclosed to it.

## Current behavior and work still needed

| Capability | Public Core today | What an interoperable hosted path still needs |
|---|---|---|
| Exact passages and review history | Implemented in the local store. | A documented mapping that preserves records and attribution across implementations. |
| Source changes | Latest source text is stored; surviving passages are re-anchored and missing ones invalidate dependent claims. | An explicit version/archive policy if complete historical source reconstruction is required. |
| Reuse scope | `private`, `project`, and `public` events, with checks before setting non-private scope. | Recipient-, purpose-, and operation-specific authorization enforced at disclosure time. |
| Two-app reuse | Shared local database or the local service. | A tested transfer or synchronization contract for separate databases and services. |
| Local HTTP access | App keys, a review interface, receipts, and filtering of unreviewed guesses. | An internet deployment's identity, tenancy, isolation, transport security, and operational model. |
| Capability choice | Deterministic `step()` selection from supplied capabilities. | Endpoint registration, resolution, authorization, and execution semantics. |
| Encryption and synchronization | No built-in end-to-end encryption or cloud synchronization. | Key custody, device enrollment and recovery, selective replication, and conflict handling. |

## A proposed integration contract

The following is design work, not an implemented Core API:

- **Stable record identity and schema versions:** retain source, passage, claim, review, and use relationships rather than flattening everything into a “memory” string.
- **Explicit transfer:** show which records are being disclosed, to whom, for what operation, and whether a copy will be retained. Preserve uncertainty and review status.
- **Enforcement at the serving boundary:** resolve the current state and authorization before releasing records; a label in a database is insufficient by itself.
- **Defined correction and withdrawal behavior:** specify how later changes are delivered and what recipients must do with dependent records. Revocation cannot erase plaintext already copied by a recipient.
- **An exit path:** test export, re-import, and continued use without a particular application or hosting provider.

Start with an explicit transfer between two real applications, then add synchronization only when their use demonstrates a need for it. A common database does not by itself solve identity, authorization, or conflict handling.

## Can an application host the first service?

Yes, as a deployment choice. An application can initially operate a service used by other applications. Keep the data-service contract separate from the application's interface and privileges, so another client does not inherit the host application's access.

Running online and making records public are separate decisions. A service can be reachable over the internet while its contents remain access controlled. Whether the service operator can read those contents depends on encryption and key custody, not on whether the client calls an API.

For the implemented local trust model, continue to [Privacy and trust boundaries](privacy.md). For runnable examples, return to the [README](../README.md).
