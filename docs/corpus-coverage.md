# Corpus coverage & freshness (`/status/#coverage`, `/corpus-coverage.json`)

Issue #1237. The status page's *Corpus coverage & freshness* section (nb, en and pl
twins, anchors `coverage`, `coverage-scope`, `coverage-freshness`, `coverage-history`,
`coverage-removed`, `coverage-local`, `coverage-forarbeider`, `coverage-links`) and the JSON resource
`https://lovspor.no/corpus-coverage.json` publish one set of facts. Both are rendered
by `lovspor build-site` from the build's one fact registry (ADR-0014 Decision 4), so for
the same inputs they cannot disagree; every reading is also ledgered in
`site-facts.json`.

## What the values are bound to

Every value belongs to one **release**: the corpus commit the site was built beside and
the lovspor commit it was built from. `corpus-coverage.json`'s `release` block names
both, with the `site-manifest.json` checksum. `release_content_id` is not known at build
time; `site-facts.json` carries it once the release is finalized.

The hosted MCP server is **not** bound to the release. It checks every hour for a new
corpus revision (`lovspor-fetch-corpus.timer`) and usually serves a newer corpus commit
than the published site; its `corpus_status` tool names the commit it serves. The hourly
drift check compares the engine, the tools and the transport, never the corpus commit, so
this difference raises no alert.

## Schema `1`

```json
{
  "schema_version": "1",
  "documentation": "https://github.com/bartoszkobylinski/lovspor/blob/main/docs/corpus-coverage.md",
  "release": {
    "corpus_commit": "<40 hex>",
    "corpus_commit_time": "<ISO 8601, the corpus commit's committer time>",
    "engine_version": "<lovspor version that emitted the corpus tree>",
    "lovspor_commit": "<40 hex>",
    "site_manifest_sha256": "<64 hex>"
  },
  "facts": [
    {
      "id": "corpus.coverage.lover.current",
      "status": "measured | unknown",
      "value": "<int | string | null>",
      "reason": "<token | null>",
      "unit": "<unit, see below>",
      "source": {"kind": "corpus | code", "artifact": "<path>", "field": "<field>"}
    }
  ],
  "not_tracked": [{"id": "source_check.last_attempted_at", "status": "not_tracked"}]
}
```

- `status: measured` — `value` is what the artifact holds. A measured `0` is a count of
  zero, never a stand-in for "unknown".
- `status: unknown` — `value` is `null`, `reason` says why (table below). Never a
  previous value, a zero or a guessed date.
- `not_tracked` — facts no component records. They are listed so their absence is
  explicit; they are never inferred.
- Instants are UTC ISO 8601 (`+00:00`). Order of `facts` is fixed.
- The schema changes only by a new `schema_version`. Fields may be added within a version;
  none is removed or renamed.

## Fields: source, calculation, update trigger, failure

The corpus facts come from the `coverage` block of the release's `site-manifest.json`,
which `lovspor publish` (`publish/coverage.py`) computes from the pinned lovverk commit —
never from the working tree or the clock. Counting reuses the lovverk README block's rule
(`corpus_readme.status_from_manifests`).
Forarbeider are counted by the MCP tools' own rule (`mcp_forarbeider.count_served`, the
predicate `list_forarbeider` reads with), from the files at the same commit.

| id | unit | calculation | changes when | unknown when (`reason`) |
| --- | --- | --- | --- | --- |
| `corpus.coverage.lover.current` | current document records | `manifest.json` records with `source_dataset=gjeldende-lover`, `status=current` | a sync commits a change and a release is published | `not_in_manifest` (manifest emitted before #1237) |
| `corpus.coverage.lover.removed` | tombstoned document records | same, `status=removed` | as above | `not_in_manifest` |
| `corpus.coverage.forskrifter.current` | current document records | `source_dataset=gjeldende-sentrale-forskrifter`, `status=current` | as above | `not_in_manifest` |
| `corpus.coverage.forskrifter.removed` | tombstoned document records | same, `status=removed` | as above | `not_in_manifest` |
| `corpus.coverage.central.manifest_generated_at` | UTC instant | `manifest.json` `generated_at`: written only by a sync run that changed the corpus | as above | `not_in_manifest`, `not_recorded` |
| `corpus.coverage.history.first_recorded_at` | UTC instant | author date of the first commit on the pinned ancestry that touched `manifest.json` (the history tools' axis). This is the first recorded state that holds legislation (in production `57c30529`, 2026-04-26T19:05:14Z, 4,522 documents), not lovverk's first commit (`27aef251`, 2026-04-22, an empty skeleton with no manifest) | never, for a full clone | `not_in_manifest`, `shallow` (shallow clone), `no_manifest` |
| `corpus.coverage.history.first_manifest_commit` | lovverk commit | that commit | never | as above |
| `corpus.coverage.local.current` | current document records | `lokale-forskrifter/manifest.json`, `status=current` | a promotion commits and a release is published | `not_in_manifest`, `no_local_dataset` |
| `corpus.coverage.local.removed` | withdrawn document records | same, `status=removed` | as above | as above |
| `corpus.coverage.local.kommune` | distinct KLASS codes | distinct `authority_id` with `authority_type=kommune` and at least one current record | as above | as above |
| `corpus.coverage.local.fylkeskommune` | distinct KLASS codes | same for `fylkeskommune` | as above | as above |
| `corpus.coverage.local.manifest_generated_at` | UTC instant | local manifest `generated_at` | as above | as above, `not_recorded` |
| `corpus.coverage.forarbeider.published` | published documents | files under `forarbeider/documents/` at the pinned commit that `list_forarbeider` serves under `documents`: one per document, never a part, a version, a staged candidate or a source page. A commit without the folder is a measured `0` | an operator publishes a forarbeid into lovverk and a release is published | `not_in_manifest` (manifest emitted before #1311) |
| `corpus.coverage.forarbeider.unreadable` | files not served | `.md` files in the same folder that `list_forarbeider` names under `unreadable` (malformed front matter, a missing provenance digest, a name that is not the `document_id`, a symlink); none is in `published` | as above | `not_in_manifest` |
| `corpus.coverage.forarbeider.by_type.<document_type>` (one each for `prop-l`, `prop-ls`, `otprp`, `innst-l`) | published documents | `published` split by the `document_type` each served file states (#1373); a family with no served file is a measured `0`. The list is `mcp_forarbeider.DOCUMENT_TYPES`, which a unit test holds equal to the engine's identity families | as above | `not_in_manifest` (manifest emitted before the split) |
| `code.schedule.sync_cron` | cron expression, UTC | the one `cron:` line of `.github/workflows/sync.yml` at `lovspor_commit` | a lovspor change to the workflow | `absent_from_checkout`, `ambiguous`, `not_configured` |
| `code.schedule.fetch_on_calendar` | systemd `OnCalendar` expression | the one `OnCalendar=` line of `deploy/digitalocean/lovspor-fetch-corpus.timer` | a lovspor change to the timer | as above |

The schedules are the *configured* cadence at the release's lovspor commit. Whether the
droplet runs the same unit is `deploy/digitalocean/sync-units.sh --check`'s question, not
this page's.

### Not tracked

| id | why |
| --- | --- |
| `source_check.last_attempted_at` | The sync workflow records nothing in the corpus on a run that finds no change (`sync/orchestrator.py`, no-change path: no manifest write, no commit). The GitHub Actions run history is the only record. |
| `source_check.last_succeeded_at` | Same. |

The corpus commit time is therefore the last **change**, not the last check: a quiet week
of successful no-change checks leaves every date here unchanged, and so does a week of
failed checks. The page says so instead of presenting either as freshness.

### Publication

Publishing (`lovspor-publish.service`) has no timer: an operator starts it
(`deploy/digitalocean/README.md`, *Publish a release*). A release whose `release_key`
equals the live one is not published again ("already live").

## Interpretation limits (stated on the page)

- Recorded history (`get_law_at`, `diff_law_versions`, `recorded_at`) is what the corpus
  held at the end of a UTC day — transaction time, not legal validity
  (`legal_validity_determined: false`; ADR-0002, ADR-0011, `docs/mcp.md`). Legal-time
  replay (#744, ADR-0020) is not public and is not described here.
- Boundaries as observed on a full lovverk clone (lovverk `a185a1dc`, lovspor `543e3f6c`,
  probed 2026-12-10; code: `snapshot.resolve_corpus_state`, `timetravel._find_revision`):
  - `recorded_at` resolves against the whole repository history. A date before lovverk's
    first commit raises `HistoryBoundaryError` naming that commit's date (2026-04-22). A
    date from 2026-04-22 to 2026-04-25 resolves to the empty skeleton and is refused with
    "carries no manifest.json; this state predates the manifest and cannot be served".
    From 2026-04-26 a state is served.
  - `get_law_at` and `diff_law_versions` follow one document: `git log --follow` on its
    current path, and its id in the manifest of that day where the path leads to another
    document or to none (`lovspor.dated_identity`). Any date on which the corpus did not
    hold that document, including a date before the repository's first commit, is
    `CorpusNotFoundError` ("did not exist in the corpus on …; call get_law_history"),
    never `HistoryBoundaryError`.
  - All three refuse a future date (`ValueError`). A shallow clone raises
    `ShallowHistoryError`, never a not-found.
  The page states this without dates beyond the two facts; history tool semantics are
  unchanged by #1237.
- A tombstone means the document left Lovdata's dataset of legislation in force. It is not
  proof of repeal and the corpus draws no repeal/removal distinction. A tombstoned slug is
  not found in the current corpus; its earlier text is readable with `recorded_at`.
- Forarbeider: the count is of documents *published* in the corpus at the release's corpus
  commit (`release.corpus_commit`), not of every forarbeid: coverage is incomplete, and a
  forarbeid absent here may exist. A forarbeid is preparatory material, not enacted law,
  published on the basis of åndsverkloven § 14 with no licence asserted — never NLOD. The
  count is in none of the central or local totals, nor in `site-manifest.json`'s
  `documents`. The hosted MCP server can serve a newer corpus commit, and so forarbeider
  published after the release; its `list_forarbeider` lists what it serves.
- Local regulations: counts are of records *published* in the corpus (observed, classified
  as enacted, reviewed, `asserted: false`, åndsverkloven § 14). The observatory monitors
  more authorities and holds unpublished artifacts; neither is counted. A count of
  municipalities is not a claim of completeness.
