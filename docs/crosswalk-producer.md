# Legislative crosswalk producer (ADR-0017, #610)

Status: implements the rulings the owner gave on 2026-11-06 on the proposal in
`docs/proposals/legislative-crosswalk-decisions-proposal-2026-11-02.md` (which
stays unchanged as the original proposal). They are recorded in lovspor-notebook
`docs/adr/ADR-0017-amendment-1-ruling.md` (#162) and in lovspor-notebook ADR-0019
(Accepted 2026-11-06), which refines ADR-0017. In short:

- D1–D11, R1 and A1 (signed approval, replay, key management) are approved.
  Under D6, history stays append-only with the A1.5 limits below.
- R2 is rejected for now: the licence statement made for the publicData endpoint
  is not accepted as confirmation for `lovtidend-avd1-2026.tar.bz2`. An approval
  must say `"R2": "rejected"`, and records resting on that archive stay
  `research_only`.
- A1.5 is in force in its interim, fail-closed form (B): a historical candidate
  gets no manifest, and a second promotion is unsupported (see "Manifest").
  Evidence for historical candidates is deferred to #818.
- On 2026-11-06, R3 (attribution wording) and R4 (regjeringen.no) stayed
  blocked. R3 is resolved by ADR-0021, below; R4 is still blocked.

This code also implements lovspor-notebook ADR-0021 (2026-11-07), which refines
ADR-0019 without changing it. The ADR holds its own status: this code is meant
to merge only after the owner has accepted it.

- **R2's historical rejection stands.** The endpoint-level statement was
  insufficient on 2026-11-06 and still is: `stated_for_endpoint` is accepted only
  when an approval says `"R2": "approved"`, and approvals say `"R2": "rejected"`.
- **A separate, dataset-level basis.** `lovtidend-avd1-2026.tar.bz2` is pinned
  `stated_for_dataset`: the current-year part of the NLOD 2.0 dataset "Norsk
  Lovtidend, Avdeling I". This rests on different evidence, not on the endpoint
  sentence:
  - Lovdata states NLOD 2.0 for that dataset;
  - its data.norge.no distribution is fetched through `/list` and `/get/` as one
    of two parts;
  - `/list` describes both avd. I files alike;
  - every member of the pinned file is under `lti/2026/` with an `LTI` dokid.
- **Fail closed around it.** No other file gets that basis: a future year, avd. II
  and `gjeldende-*` stay `inferred_same_dataset`. A cited member of the 2026
  archive must be a plain path under `lti/2026/`, with no `.`, `..` or empty
  segment.
- **R3, exact scope.** The manifest carries the attribution NLOD 2.0 §5 asks for,
  with the source name Lovdata brukervilkår 2.3 asks for: Lovdata named as
  source, the licensor, the dataset, source and licence links, a change notice,
  no endorsement and no other licence granted. This covers data derived from
  Lovtidend avd. I, in the crosswalk manifest only. It does not cover another
  dataset, Stortinget (R1, unchanged) or any publication.
- **R4 stays blocked.** Corrections are never promoted.

A ruling is not a release. Publication stays NO-GO. `approval-signers` names one
trusted signer, the owner's key (principal `lovspor-owner`, #840), and nothing here
publishes, tags, pushes, or writes into `lovverk`.
Publishing a dataset needs a separate owner decision.

All commands sit on the `ops` group (`lovspor.cli` is at its size ratchet).

The inputs `--laws`, `--previous` and `--input` may be a regular file or a pipe: a process substitution
(`--laws <(...)`), `/dev/stdin` fed by a pipe, or a named FIFO. A pipe is read up
to its size limit plus one byte, never to end of file. A FIFO whose writer has not
opened it within two seconds is refused (`is a pipe with no writer`) instead of
waited on forever (#817). A directory, a terminal, `/dev/null` or any other device
is refused (`is not a regular file or pipe`). The approval proof files under
`--approval-proof` and the signature stay regular files only.

Every write (the capture cache, its staging directory, every output file) is
checked on the fully resolved path before anything is created
(`lovspor.crosswalk.paths`). It is refused inside a Git clone, worktree or
submodule (gitignored directories included), inside the Lovverk corpus
(`LOVVERK_CORPUS_PATH`, or a `manifest.json` + `lover/` root), through a symlinked
cache or staging directory, or into a non-empty cache. A refusal creates no file,
so raw Lovdata archives never land in a checkout. `scripts/study_52.py capture`
defaults to `data/cache/study-52` inside this repository and is therefore refused
now; pass `--cache` outside the checkout.

| Step | Command | Network | Writes |
|---|---|---|---|
| Capture | `lovspor ops crosswalk capture --cache DIR --laws FILE --lovverk-commit SHA` | Lovdata publicData, `data.stortinget.no/eksport` only | a new, empty cache directory outside every Git checkout and Lovverk (write-once) |
| Build | `lovspor ops crosswalk build --cache DIR --output FILE [--previous FILE]` | none | one new canonical JSONL file |
| Research capture | `lovspor ops crosswalk capture --besl-o --cache DIR --laws FILE --lovverk-commit SHA` | as Capture, plus `data.stortinget.no/eksport` saker listings and cases for Besl. O. | a new, empty cache directory (write-once); research only, see "Besl. O. research build" |
| Research build | `lovspor ops crosswalk build-research --cache DIR --output FILE [--producer-commit SHA]` | none | one new `2.0.0-research` JSONL file; never a release input |
| Release build, 2.0.0-rc | `lovspor ops crosswalk build-rc2 --cache DIR --output FILE [--previous FILE] [--producer-commit SHA]` | none | one new `2.0.0-rc` JSONL file; see "2.0.0-rc release contract" |
| Lagting import | `lovspor ops crosswalk import-lagting --base DIR --lagting DIR --cache DIR` | none | a new capture: the base copied byte for byte plus the verified Lagting meetings and agendas (stage `confirmation`) |
| Compose | `lovspor ops crosswalk compose --part KINDS=FILE --part-cache DIR ... --output-dir DIR [--baseline FILE]` | none | `unified-input.jsonl`, `composition.json`, `compose-report.json` (each write-once) |
| Composed check, gate, manifest | `lovspor ops crosswalk composed --composition FILE --part-cache DIR ... [--baseline FILE] check\|release-candidate\|manifest ...` | none | as the single-capture command |
| Check | `lovspor ops crosswalk check --input FILE [--previous FILE] [--cache DIR [--strict]]` | none | nothing; exit 1 on any problem |
| Release candidate | `lovspor ops crosswalk release-candidate --input FILE --approval FILE --cache DIR --output FILE` (signature in `FILE.sig`) | none | one new JSONL file |
| Manifest | `lovspor ops crosswalk manifest --input FILE --output FILE [--cache DIR [--approval-proof DIR]]` | none | one new manifest file |

- **Capture** (`lovspor.crosswalk.capture`):
  - Reads every Lovtidend avd. I archive the catalogue lists, the decision sessions' listings and every case a listing hint proposes.
  - Paces Stortinget under 100 calls a minute.
  - Retries at most three times, and only on a 429, a 5xx or a transport failure.
  - Refuses redirects.
  - Records every refusal as that refusal.
  - Stores each object once under its digest.
  - regjeringen.no is never fetched while R4 is open.
  - Records `lovtidend_member_selection` in the capture manifest: the version of
    the rule that chose which archive members were read (see "Archive member
    selection").
- **Build** (`lovspor.crosswalk.build`):
  - Reads the scope (law ids, Lovverk commit) the capture recorded. A capture
    made before scopes were recorded (the 2026-11-02 study cache) is refused
    with `this capture records no scope`: recapture it with `capture --laws
    --lovverk-commit` (#793). The library still accepts a scope the caller states
    in `BuildOptions`; no scope is ever inferred from the cached bytes.
  - Re-hashes every cached object against the manifest.
  - Reads only the `discovery` stage, never a label.
  - Keeps every act in scope, attested or not.
  - Writes `research_only` records only.
  - Is append-only against `--previous`: an act whose content changed gets a new
    `research_only` revision; an unchanged one gets none, so a promoted
    `release_candidate` revision is kept, never demoted by a rebuild.
  - The same inputs give the same bytes.
- **Check** (`lovspor.crosswalk.check`) fails on:
  - anything that is not canonical;
  - any contract or history problem;
  - any previous revision that is missing or rewritten;
  - evidence identities a rebuild from the cache does not reproduce;
  - a record whose substance differs from its rebuild from the cache (#1139,
    #1047): its status, `edge_status`, decision, `sak_id`, reason, reason code,
    sanction events or any other field the build's `substance` keeps, the same
    comparison that decides whether a build appends a revision. Reproduced
    evidence is not a reproduced verdict, so this runs on every check given a
    cache, not only under `--strict`, and names the fields that differ. Revision,
    `observed_on`, `source_pins` (archive pins and commits), `release_state` and
    each evidence item's `body_sha256` and `retrieved_at` are left out.

  It reports two weaker outcomes apart: acts the capture does not cover
  (`not reproduced from a capture`), and acts whose identities are reproduced but
  whose claimed raw bytes (an evidence `body_sha256` or an archive pin) are not
  this capture's (`with raw bytes not in this capture`). The second is byte-only
  source drift or a made-up digest; it never fails the file, and it is never
  certified or promoted. Drift is judged only once identities and substance
  agree: a changed verdict is a problem, never drift.

  `--strict` (only with `--cache`) turns both weaker outcomes into failures: exit
  1 and one `problem:` line per act. Use it wherever the file must rest on exactly
  this capture's bytes; the default stays a report so a research file built from
  an earlier capture can still be checked against a newer one.
- **Release candidate** (`lovspor.crosswalk.release`):
  - Needs an approval file that the owner writes for the input's SHA-256:

    ```json
    {"input_sha256": "<64 hex>", "approved_by": "...", "approved_on": "YYYY-MM-DD", "R1": "approved", "R2": "approved"}
    ```

    `R2` is `approved` or `rejected`. The tool never writes this file.
  - `approved_by` is text and authenticates nobody (#792). The approval counts
    only with a detached SSH signature over its exact bytes, beside it as
    `<approval>.sig`, made in the namespace `lovspor-crosswalk-approval`:

    ```bash
    ssh-keygen -Y sign -f <owner key> -n lovspor-crosswalk-approval approval.json
    ```

    The signer must be listed in `src/lovspor/crosswalk/approval-signers`
    (OpenSSH allowed_signers format). It names exactly one signer: the owner's
    own `ssh-ed25519` public key, principal `lovspor-owner`, restricted to
    `namespaces="lovspor-crosswalk-approval"`, added by the owner in a change they
    made and merged (#840). `tests/unit/test_crosswalk_shipped_signers.py` pins
    its fingerprint, so another signer, a wider namespace or a changed key fails
    CI. A file with no signer line refuses every approval (`no trusted approval
    signer is configured: release candidates stay blocked`). No tool or agent
    creates, chooses or adds a key.
  - Promotes, as a new revision, only active attested records that the capture reproduces, raw bytes included, and whose cited archives have an accepted licence basis: `stated_for_file` and `stated_for_dataset` always, `stated_for_endpoint` only under `"R2": "approved"`, `inferred_same_dataset` never. A record citing a member of a `stated_for_dataset` archive outside that archive's Avdeling I year (`lti/2026/`) stays `research_only`.
  - Corrections stay out while R4 is blocked.
- **Manifest** (`lovspor.crosswalk.manifest`):
  - Is derived only from the checked file.
  - A file whose current records include a `release_candidate` gets a manifest
    only with `--cache`, and only when every current candidate is reproduced
    from that capture, raw bytes included; its `provenance` block names the
    capture manifest's SHA-256. A research manifest written without `--cache`
    carries `"provenance": {"verified": false, ...}` saying so.
  - `provenance.verified` means checked against the named capture with every
    current `release_candidate` reproduced from it. `provenance.fully_reproduced`
    says whether every current record was, raw bytes included: a research file
    with drift has `verified: true`, `fully_reproduced: false` and names the acts
    in `not_reproduced` / `raw_bytes_not_in_capture`. Without `--cache` both are
    `false`.
  - A `release_candidate` file also needs `--approval-proof DIR` holding
    `approval.json`, `approval.json.sig` and `approved-input.jsonl` (#792). The
    signature is verified as above, then the gate is replayed:
    `promote(approved-input.jsonl, approval, capture)` must give the file byte for
    byte. A hand-edited `release_state`, a rewritten earlier revision, drift, a
    wrong pin or another approval's output gets no manifest. The manifest's
    `approval` block names the approved input, approval, signature and trusted
    signers file by SHA-256, plus the signer's principal. Research manifests carry
    no `approval` block and are unchanged.
  - The approved input must be `research_only` in every revision. A candidate
    revision it carried would pass through the gate untouched and look proven by
    an approval that never authorized it.
  - A `release_candidate` revision that is no longer current (a candidate later
    withdrawn or superseded, or a forged revision 1) still claims a past owner
    authorization. The file keeps it as written, append-only, and gets **no
    manifest** (ruling A1.5, interim variant B, fail-closed). Files with no
    candidate revision anywhere, withdrawals included, are unaffected.
  - Not supported for now, by that rule:
    - a second promotion of a file that already holds a candidate: its approved
      input carries the first candidate and is refused;
    - withdrawing or superseding a candidate in a file that is to be described:
      the file stays valid under `check` but gets no manifest.

    Evidence for past candidates is deferred to #818: proof chains, key rotation
    and revocation of past approvals, replay under the recorded
    `producer_commit`, and manifest versioning.
  - `approval.json`, its `.sig` and `approved-input.jsonl` must be regular files:
    a FIFO, device, directory or a symlink to one is refused before anything is
    read, so a proof directory cannot hang the gate. ssh-keygen verifies a
    private copy of the signature bytes that were read, so the manifest's
    `signature_sha256` is of exactly the signature that was verified.
  - Holds the counts, commits, archive pins, parser versions, source terms (with the date they were read and the statement relied on), the attribution (wording in nb and en, plus the structured Lovdata source) and the unresolved blockers (R4, and the separate publication step).
  - Has no wall clock and no `released` state.

The contract is `src/lovspor/crosswalk/legislative-crosswalk-1.0.0-rc.schema.json`
plus the producer invariants in `lovspor.crosswalk.contract`. The v0 schema
Politik #178 reads (`docs/research/schemas/legislative-crosswalk-v0.schema.json`)
is unchanged.

`stated_for_dataset` widened the `licence_basis` enum without a version change.
That is allowed only because `1.0.0-rc` is an unpublished pre-release: every
earlier record still validates, and no `1.0.0-rc` file has left the private
workspace. A strict `1.0.0-rc` reader written before the change rejects the new
value, fail-closed. Politik's research reader (#185 there) took the value on
2026-11-08 and merged on 2026-11-09: it accepts `stated_for_dataset` only on
`lovtidend-avd1-2026.tar.bz2`, binds each cited member to its archive's year, and
requires the manifest's NLOD 2.0 attribution for such a file. It still refuses
every `release_candidate`; the opt-in reader that verifies the owner's signed
approval itself (#186 there) merged the same day, and so did the law page's
case evidence built on that reader (#193 there). That feature is off by
default and stays off until the owner turns it on; none of the three merges
grants publication, which remains a separate owner step. ADR-0021 ("Contract
version"): once any `1.0.0-rc` file leaves the private workspace, or once
Politik #185 merges, a further enum change needs a version bump. #185 has
merged, so the `1.0.0-rc` enum is frozen from 2026-11-09; this freezes the
contract and publishes nothing.

## Parsed identities

Every raw-captured evidence item carries `body_sha256` (which bytes were read)
and `parsed_identity_sha256` (what the named parser extracted from them):
SHA-256 of the canonical JSON (sorted keys, no whitespace, UTF-8) of the fields
below (proposal item g). The fields are fixed per parser version, and a change to
them is a new parser version; identities under different parser versions are
never compared. `lovspor.crosswalk.identity` builds each one, and
`tests/unit/test_crosswalk_identity_docs.py` checks this table against it.

<!-- parsed-identities:start -->
| parser version | evidence role | identity fields |
|---|---|---|
| `lovtidend-identity-1` | `law_identity`, `law_decision_pair` | `law_id`, `lovvedtak` |
| `besl-o-header-1` | `law_decision_pair` | `law_id`, `besl_o` |
| `sak-xml-2` | `decision_case` | `sak_id`, `sak_sesjon`, `lovvedtak` |
| `lovvedtak-discovery-2` | `decision_publication` | `session_id`, `lovvedtak` |
| `besl-o-discovery-4` | `decision_hint` | `session_id`, `innst_o_parser_version`, `proposals` |
| `besl-o-discovery-5` | `decision_hint` | `session_id`, `innst_o_parser_version`, `proposals` |
| `sak-besl-o-1` | `decision_case` | `sak_id`, `typed_besl_o` |
| `lagting-meetings-1` | `confirmation_session` | `session_id`, `lagting_meetings` |
| `lagting-agenda-1` | `decision_confirmation` | `decision`, `sak_id`, `innst_o`, `mote_id`, `item_number` |
<!-- parsed-identities:end -->

`besl-o-discovery-4` exists only in a `2.0.0-research` file, `besl-o-discovery-5`
only in a `2.0.0-rc` file; `sak-besl-o-1` in either. `besl-o-discovery-5` hashes
the same fields as version 4, but each proposal's `sak_ids` are the cases whose
`henvisning` names that Innst. O. or the act's Besl. O. anywhere in its text
(#1405), not only as a whole comma-separated item. For `besl-o-discovery-4`,
`session_id` is the session of the saker listing, `innst_o_parser_version` is the
version of the parser that read the act's Innst. O. references from its Lovtidend
header (`innst-o-header-1`), and `proposals` has one item
per distinct Innst. O. of the act's header, in (session, number) order:
`{"innst_o": {"session_id", "number"}, "sak_ids"}`. `sak_ids` holds the sorted,
distinct cases whose `henvisning` in that listing names exactly that Innst. O.
The same cases proposed for another Innst. O. give another identity. Reordering
or repeating the listing's items, or the header's references, does not. A listing
that does not parse has no proposals and gives no `decision_hint`. Which
Innst. O. are asked about comes from the act's header, so this identity rests on
two inputs: the listing's bytes, pinned by the item's `body_sha256`, and the
Lovtidend member, pinned by the record's `law_identity` evidence, as read by the
named Innst. O. parser. Because that parser's version is hashed into the
identity, a new reading of the header can never keep an old identity: a new
`INNST_O_PARSER_VERSION` gives every hint a new `parsed_identity_sha256`, and
`tests/unit/test_crosswalk_besl_o_innst_o_provenance.py` requires the discovery
version to be bumped with it. The Innst. O. parser version is not a separate
record field (the `2.0.0-research` schema has none); it reaches the file only
through this identity.

Earlier versions are superseded:

- `besl-o-discovery-1` hashed `session_id` and `innst_o`: the session of the
  saker listing and the Innst. O. references of the act's header. It did not hash
  the cases the listing actually proposed, so two different bodies of the same
  listing got one identity (#1069).
- `besl-o-discovery-2` (#1069) hashed `session_id`, `innst_o` and
  `proposed_sak_ids`. `session_id` was the session of the saker listing, `innst_o`
  the list of all Innst. O. references in the act's header, and `proposed_sak_ids`
  the sorted, distinct cases whose `henvisning` in that one listing named any of
  them. That union lost which Innst. O. proposed which case: a header with several
  Innst. O. could get the same identity from different proposals.
  `besl-o-discovery-3` replaced it with one `proposals` item per Innst. O. (#1074),
  and `besl-o-discovery-4` (above) superseded that version in turn.
- `besl-o-discovery-3` did not hash the version of the Innst. O. parser, so a
  changed reading of the header could keep the same identity (E18.25 review, F1).

## Archive member selection (#1093)

`read_lovtidend_members` decides which members of a Lovtidend avd. I archive are
read for an act: those whose path names the act (`nl-` or `sf-`), minus any whose
readable `legacyID` names another kind of document (#1059). A member naming
another `LOV-` id, a member without a `legacyID` and a member that is not
well-formed XML stay candidates, and several candidates are kept, never chosen
between. `LOVTIDEND_MEMBER_SELECTION_VERSION` (`lovspor.legislative_chain`)
names this rule; `lovtidend-member-selection-1` is the rule since #1059.
`tests/unit/test_lovtidend_member_selection_version.py` pins the members each
version keeps for a fixed set of cases:
- a valid act;
- an `sf-` member that declares `FOR-`, and one that declares another kind;
- a member that names another `LOV-` id;
- a `legacyID` in lower case, and one without the dash;
- no `legacyID`;
- malformed or empty XML;
- a tar member that is not a regular file;
- several candidates.

A change to the selector that moves any of these cases fails the test until the
version is bumped and a new pinned selection is added. A change that leaves every
pinned case as it was is not caught, so the test is a regression guard, not a
proof that the rule is unchanged.

The selection reads the header through `_header_value`, which identity parsing
also uses (`CHAIN_PARSER_VERSION`). A change to `_header_value` can therefore move
both the selection and the parsed identities, and has to be judged against both
versions.

A new capture (`capture`, with or without `--besl-o`) writes the version as the
top-level `lovtidend_member_selection` of `capture-manifest.json`. The selection
also decides what a capture fetches from Stortinget, because the saker listings
and cases follow the decisions the selected members cite.

A capture written before the field existed is read as `unknown`
(`lovspor.crosswalk.cache.member_selection`). It is never given the current
version and its manifest is never rewritten; its bytes, and every digest that
pins them, stay as they are.

The limits of what this says:

- The selection version names which documents were read. `CHAIN_PARSER_VERSION`
  (`lovtidend-identity-1`) names how a kept document's header identity is
  parsed, and is what evidence carries. Neither stands in for the other.
- The field is a record, not a replay: the code keeps only the current rule, so
  a capture recorded under an older version cannot be re-read under that version.
- `build` and `check` read the capture under the current rule whatever the
  manifest records, and neither writes the version into a crosswalk file, its
  schema or a manifest.

## Besl. O. research build (E18, lovspor-notebook ADR-0030)

A research-only path for acts whose Lovtidend header cites a Besl. O. instead of
a Lovvedtak. It never touches the `1.0.0-rc` contract, the frozen P6 file or any
release step, and nothing here asks for publication.

- **Capture: `lovspor ops crosswalk capture --besl-o`.** The default capture plus,
  for every act whose header cites exactly one Besl. O. and no Lovvedtak, the
  data.stortinget.no `eksport/saker` listings of the decision session and the one
  before, and every case (`eksport/sak`) whose `henvisning` in those listings
  names one of the header's Innst. O. or its Besl. O. anywhere in its text
  (#1405; a superset of the cases the research reading proposes). The manifest records
  `"decision_kinds": ["lovvedtak", "besl_o"]`. A capture without `--besl-o`
  fetches no Besl. O. source and reads no Innst. O.
- **Build: `lovspor ops crosswalk build-research`.** Offline, from a `--besl-o`
  capture only; any other capture is refused ("this capture holds no Besl. O.
  sources"). Every record is `2.0.0-research` and `research_only`. The law
  records are read with the Innst. O. opt-in (`innst_o=True`): the header's
  Innst. O. are read for every act whose header cites at least one Besl. O. and
  no Lovvedtak, and such a record names the Innst. O. parser that read it, also
  when the header cites none, so a true `no_hint` is told apart from a header
  that was never read. Reading the header is not yet a chain: only an act whose
  header cites exactly one Besl. O. gets a Besl. O. decision edge and a
  discovery; one citing several is `ambiguous` and nothing is chosen. Discovery
  over a law record without that reading is refused, never reported as
  `no_hint`. `lovspor ops crosswalk build` has no research switch and its output
  is unchanged.
- **Chain.** One confirming case (its typed Besl. O. matches the header's
  session and number exactly, and its link, when present, agrees) gives
  `attested` with that `sak_id`. A contradicting case gives `contradicted`;
  several confirmations, or several Besl. O. in the header, give `ambiguous`; no
  proposing listing, no confirmation, or an unread or unparsed listing or case
  give `unresolved`. Nothing chooses between candidates.
- **Evidence and versions.** Besides the act's `law_identity`
  (`lovtidend-identity-1`) and `law_decision_pair` (`besl-o-header-1`), an
  attested Besl. O. edge carries one `decision_hint` per saker listing read
  (`source_url` the listing, `upstream_id` `saker/<session>`,
  `besl-o-discovery-4`) and one `decision_case` (`upstream_id` `sak/<id>`,
  `sak-besl-o-1`); every item pins `body_sha256`, `parsed_identity_sha256` and
  `retrieved_at` as in "Parsed identities" above. A record that is not attested
  carries no hint or case evidence; its `reason` says why.
- **Isolation from release.** `release-candidate`, `manifest` and promotion
  read the release contracts `1.0.0-rc` and `2.0.0-rc` only and refuse a
  `2.0.0-research` file ("research only and never a release candidate"); a
  research file is also refused as `--previous` of a default build, because
  records may not mix schema versions. The research build keeps the
  `besl-o-discovery-4` reading and its bytes; the release reading is
  `2.0.0-rc`'s (below).
- **Verification.** `lovspor ops crosswalk check --input FILE --cache DIR
  --strict` rebuilds every record from the capture's bytes and fails unless the
  evidence identities, the record's substance (its verdict included) and the raw
  bytes they claim are reproduced. The substance comparison also runs without
  `--strict` whenever `--cache` is given.
- **Determinism.** The same capture and the same `--producer-commit` give a
  byte-identical file.

## 2.0.0-rc release contract (E19.01)

A separate, versioned release contract that admits both decision kinds. It is a
new schema file (`legislative-crosswalk-2.0.0-rc.schema.json`), never
`2.0.0-research` renamed: research stays `research_only` and refused by every
release path, and the `1.0.0-rc` and `2.0.0-research` schema files are unchanged
byte for byte (both pinned by `tests/unit/test_crosswalk_rc2_contract.py`).
Nothing here signs, promotes or publishes: an owner approval of a `2.0.0-rc`
input is a separate owner step, and ADR-0030 O3 and O5 stand until a new ADR.

- **Records.** `schema_version` is `2.0.0-rc`; `release_state` is
  `research_only` or `release_candidate`, never `released`. A decision is
  `{kind, session_id, number}` with `kind` `lovvedtak` or `besl_o`. An attested
  Besl. O. chain also records the Innst. O. its own Lovtidend header cites:
  `decision.proposal = {"kind": "innst_o", "session_id", "number"}`. It enters
  the record's substance, so `check` reproduces it; a Lovvedtak decision and a
  Besl. O. decision whose case is not attested carry none. No field states a
  division, a representative, a paragraph or a vote (`additionalProperties:
  false` throughout).
- **Invariants** (`lovspor.crosswalk.contract.rc2_problems`, `2.0.0-rc` only).
  Every evidence item is read by its kind's parser for its role: Lovvedtak
  `lovtidend-identity-1` (identity and pair), `lovvedtak-discovery-2`
  (publication), `sak-xml-2` (case); Besl. O. `lovtidend-identity-1` (identity),
  `besl-o-header-1` (pair), `besl-o-discovery-5` (hint), `sak-besl-o-1` (case).
  So a Besl. O. record never carries a publication list and a Lovvedtak record
  never a hint. An attested Besl. O. case rests on exactly the two listings of
  its session and the one before, and its case evidence is the record's own sak.
- **Build: `lovspor ops crosswalk build-rc2`.** As `build`, writing
  `2.0.0-rc`. Besl. O. chains are read only from a capture with the Besl. O.
  opt-in; from any other capture the file holds Lovvedtak chains only and a
  Besl. O. act stays `unsupported`. The Besl. O. reading is `besl-o-discovery-5`
  (#1405): a sak whose listing item names the Innst. O. or the Besl. O.
  anywhere is a candidate, so a competitor the capture never read leaves the
  chain `unresolved` ("candidate saker not read"), and one that types the same
  decision makes it `ambiguous`. A confirmed case attests only when the header
  cites exactly one Innst. O., the proposal it records.
- **Compose: `lovspor ops crosswalk compose`.** One unified input from several
  verified captures, no new fetch. Each `--part KINDS=FILE` is a fresh
  `2.0.0-rc` build (revision 1, `research_only`) and its `--part-cache`; it must
  pass `check --strict` against that capture first. A part contributes the acts
  whose decision kind it names. An act a later part also holds must have the same
  substance there (everything but its revision, pins and capture-specific bytes
  and times), or nothing is written; the first part keeps it. With `--baseline`,
  every current candidate of that `1.0.0-rc` release must be in the result with
  the same act, decision (kind `lovvedtak`, session, number), `sak_id` and
  attested edges, or nothing is written. `composition.json` names per part the
  capture manifest digest, the act ids taken, and facts recomputed from those
  records whenever the composition is read: their canonical digest
  (`records_sha256`), the decision kinds actually taken and the commits they
  pin; and the unified input's digest, the baseline's digest and preserved count,
  and every act a part held that the file leaves out (`excluded`: act, part,
  kind, status, reason). `compose-report.json` gives each part file's digest, the
  per-part counts, duplicates, conflicts, the union and its counts per kind and
  status, and the same excluded list.
- **Composed check, gate and manifest: `lovspor ops crosswalk composed`.** The
  group's options name the composition, each part's capture in its order, and the
  baseline it names (required when it names one). Every act is rebuilt from its
  own part's capture; an act no part names, or one the composition names that is
  not in the file, is a problem; every fact the composition states about the
  file (input digest, per-part records digest, kinds, commits, excluded acts) is
  recomputed and a difference is a problem; the baseline's links are compared
  again. A `2.0.0-rc` candidate is made or described only through `composed`
  with a composition that names the baseline and the baseline given: the
  single-capture `release-candidate` and a candidate `manifest` refuse a
  `2.0.0-rc` file ("keeps every link of the deployed 1.0.0-rc release"), so no
  release can skip the link-by-link baseline rule. The
  approval model, namespace and trusted signers are unchanged: an approval binds
  the input's SHA-256, whose every record says `2.0.0-rc`, so a `1.0.0-rc`
  approval can never promote a `2.0.0-rc` input. The gate runs the same rules in
  the same order for both kinds and adds the release invariants as a last check
  ("breaks a 2.0.0-rc release invariant"). The proof of a composed release names
  the composition's digest where a single-capture proof names the capture's.
- **Manifest, `manifest_version` 2** (`2.0.0-rc` only; a `1.0.0-rc` manifest is
  unchanged byte for byte). It adds `schema_version` read from the file, counts
  per decision kind, status and release state, the capture manifest digests and
  the composition, Stortinget among the attributed sources, the baseline release
  digest and preserved count, and in `unresolved_blockers` ADR-0030 O3 (one
  confirmation per Besl. O. chain; publication needs a separate ADR and consent)
  and O5 (Stortinget `eksport/saker` and `eksport/sak` approved for research
  only).

## Besl. O. publication gate (ADR-0032)

ADR-0032 (lovspor-notebook, accepted 2026-12-21) rules Besl. O. publication
(ADR-0030 O3, O5). This section states how the producer enforces it. Nothing
here signs or publishes.

- **Second confirmation, `lagting-agenda-1`** (`lovspor.lagting_agenda`). A new
  parser of a separate record. It shares no code or identity with
  `sak-besl-o-1`, `besl-o-discovery-*` or `besl-o-header-1`.
  - It reads `eksport/moter`: the Lagting meetings of a session
    (`mote_ting = lagting`, `lagting-meetings-1`).
  - It reads `eksport/dagsorden`: one meeting's agenda, refused unless it is
    that Lagting meeting's own.
  - An item counts only if its type is `Besl.` and its `henvisning` opens with
    "Besl. O. nr. N (S)". A "jf." cross-reference, a date, a title or a URL
    never counts (O-A2). Every Innst. O. that the item names is read.
  - The case export and the agenda are **two records of Stortinget's one
    system**, not two independent institutions. A shared origin in
    Stortinget's case database is not excluded; this is the risk the owner
    accepted in O-A1.
- **Capture.** The agendas were captured once, privately (E19.02).
  `import-lagting` brings them into a new capture with no fetch:
  - the base capture is copied byte for byte;
  - every Lagting body is re-hashed against its line in the private
    `capture-manifest.jsonl` and stored under its digest;
  - each body keeps its original URL and retrieval time;
  - the new manifest names the digests of both manifests;
  - the base capture is never changed.

  Raw bodies stay outside every repository and every release (O-B2).
- **Outcome per attested Besl. O. chain** (D-A2, D-A3), recorded as
  `second_confirmation {outcome, parser_version, reason?}`:
  - `UNVERIFIABLE`: the decision session is not complete. A session is
    complete when its listing parses and names Lagting meetings, and every
    such meeting's agenda is captured and parses.
  - `SINGLE_SOURCE`: the session is complete and no item heads this Besl. O.
  - `CONFLICT`: an item heads it with another sak, another Innst. O. or
    several, or the item is on the agenda of a meeting of another session.
  - `CONFIRMED_TWICE`: every heading item has the record's sak and exactly
    one Innst. O., which is the record's `decision.proposal`.

  Nothing is chosen.
- **Evidence** (2.0.0-rc):
  - `confirmation_session`: the decision session's `eksport/moter` listing
    (`moter/<S>`, `lagting-meetings-1`, identity `session_id`,
    `lagting_meetings`), present once completeness is established;
  - `decision_confirmation`: one per heading item, present only for
    `CONFIRMED_TWICE` (`dagsorden/<meeting>`, `lagting-agenda-1`, identity
    `decision`, `sak_id`, `innst_o`, `mote_id`, `item_number`).

  The digest of every agenda is in the capture manifest, which the
  composition and the manifest name. Both items are part of the substance, so
  `check --strict` reproduces them.
- **The ruling, pinned in code** (`lovspor.crosswalk.besl_o_ruling`). One
  frozen value holds:
  - the ADR's path, its notebook merge commit and the SHA-256 of its text;
  - the date it was accepted and the rulings;
  - the parser name and the digest of its source modules (the agenda parser, the
    D-A2 classification, the Lagting import and the gate's admissibility rule);
  - the endpoints `eksport/saker`, `eksport/sak` (O-B1), `eksport/moter` and
    `eksport/dagsorden` (O-B2);
  - the sessions 2000-2001 to 2008-2009.

  Its canonical JSON digest is the ruling digest. No environment variable, CLI
  option or file sets or overrides it.
- **Approval.** For a 2.0.0-rc input, the owner's approval may carry a sixth
  field, `besl_o_ruling_sha256`. It is signed with the same key in the same
  namespace. A 1.0.0-rc input refuses it, so its approval stays exactly five
  fields.
- **Gate.** After every other rule, and for 2.0.0-rc `besl_o` records only, a
  record is withheld when any of these holds, checked in this order:
  1. no ruling is pinned ("Besl. O. publication is not ruled (ADR-0030
     O3/O5)");
  2. the running parser's source modules are not the ruled ones;
  3. the approval does not sign the pinned ruling's digest;
  4. the record lacks an admissible second confirmation ("has no second
     confirmation"). Admissible means `CONFIRMED_TWICE` with
     `decision_confirmation` from the ruled parser, the session's listing
     present, the session among the ruled sessions, and every Stortinget
     source among the ruled endpoints.

  Lovvedtak records are promoted as before. A signature alone authorises
  nothing.
- **Manifest version 2.** It also states:
  - the pinned ruling and its digest (`besl_o_ruling`);
  - in the approval block, the signed and the pinned ruling digests;
  - the confirmations note: two records of Stortinget's one system, the
    accepted correlation risk, links derived by Lovspor, no vote inferred, no
    raw body published.
