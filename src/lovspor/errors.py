"""Exception hierarchy for lovspor.

All recoverable failures inherit from `LovsporError` so callers can catch
the family without resorting to bare `Exception`.
"""


class LovsporError(Exception):
    """Base exception for all lovspor errors."""


class NetworkError(LovsporError):
    """Network-related failure: timeout, connection error, or HTTP 5xx."""


class StortingetStatusError(NetworkError):
    """data.stortinget.no answered with a status other than 200 (#610).

    Carries the status, so a study can record a 429 refusal or a missing case
    as that failure instead of reading it as an empty listing or crashing.
    """

    def __init__(self, status_code: int, url: str) -> None:
        super().__init__(f"Stortinget HTTP {status_code}: {url}")
        self.status_code = status_code
        self.url = url


class ParseError(LovsporError):
    """Failed to parse upstream data (XML, JSON, or manifest)."""


class TemporalDerivationError(ParseError):
    """A temporal layer cannot be derived without losing or inventing facts."""


class RenderError(LovsporError):
    """Rendering produced output that lost source content.

    Distinct from ``ParseError`` (input was well-formed and parsed): the
    renderer dropped text that was present in the XML, so committing the
    output would publish an incomplete legal document.
    """


class ExtractionError(LovsporError):
    """Failed to safely extract or validate an archive."""


class ConfigError(LovsporError):
    """Misconfiguration: invalid env var, malformed config file, bad path."""


class CorpusStateError(LovsporError):
    """The corpus git repo is in an unexpected state to start a sync.

    Currently raised when the worktree is dirty at sync start, which
    means a prior sync wrote the manifest (the change-detection source of
    truth) but crashed before committing it. Proceeding would read the
    uncommitted manifest, classify everything unchanged, and silently
    drop the work — so the sync aborts loudly instead.
    """


class ManifestRecordLossError(CorpusStateError):
    """A manifest write would drop a ``doc_id`` the manifest it replaces holds.

    A record keyed by ``doc_id`` may change status but never disappear
    (#871, ADR-0026 draft point 1): a lost record frees its slug for the next
    document and loses the document's identity. The write is refused before
    anything reaches disk; the message names the missing ``doc_id``s.
    """


class SlugOwnershipError(CorpusStateError):
    """A slug would change owner (#871, ADR-0026 draft point 2).

    ``slugs.json`` maps every slug the corpus has published to its owning
    ``doc_id`` and the basis of that ownership (``first-holder``, or
    ``threshold-exception`` with the earlier holders recorded as prior
    holders); an entry is never deleted and its owner never changes, so no
    other document ever answers at the owner's address.
    """


class HistoryIdentityError(CorpusStateError):
    """A per-document history record would change identity or lose events (#871)."""


class IdentitySchemaError(CorpusStateError):
    """The corpus's identity schema cannot be enforced as declared (#871).

    ``identity.json`` declares the identity schema the corpus is at. A corpus
    that declares the enforced schema and lacks a readable ``slugs.json``, a
    declaration that is unreadable or names a version this engine does not
    know, a ``slugs.json`` that no declaration covers, an undeclared corpus
    whose git history shows it was migrated (or cannot be read in full), and
    a registry that misses an address the manifest holds all fail closed:
    slug ownership is never silently left unenforced.
    """


class IdentityMigrationError(LovsporError):
    """The offline identity migration cannot read its input (#871).

    A missing ``manifest.json`` at the base, an unreadable revision, or a
    base that is not a commit: the plan is refused rather than computed from
    a partial walk.
    """


class ReadmeBlockError(LovsporError):
    """The corpus README's generated corpus-status markers are not one ordered pair.

    The engine owns only the text between the markers (#661). With a marker
    missing, doubled or out of order it cannot tell its block from the
    hand-written prose, so it changes nothing rather than guess.
    """


class CorpusNotFoundError(LovsporError):
    """Raised when the requested doc or corpus path is not present."""


class AmbiguousSlugError(CorpusNotFoundError):
    """A slug that more than one *current* record claims (issue #243).

    A subclass so every handler that turns ``CorpusNotFoundError`` into a
    tool error keeps doing so; distinct because the answer is different:
    the documents exist, and the slug alone cannot pick one. The message
    names every candidate. Picking a winner (the old first-wins index) hid
    one document from every slug lookup with no signal that it was there —
    the real corpus carries one such pair, ``bergverksordning-for-svalbard``,
    a lov and a forskrift.
    """


class LocalCorpusError(CorpusNotFoundError):
    """A file of the local-regulations dataset is absent or not its contracted shape.

    A subclass so every tool keeps reporting it as a corpus error; distinct
    from "no such regulation" because the regulation is listed and its files
    disagree with the listing (ADR-0016 Decision 3). Serving it anyway would
    serve text without the observation label it must carry.
    """


class LocalScopeError(LovsporError):
    """A capability asked of a document of the dataset it is not served for.

    Local regulations are served opt-in and slice by slice (ADR-0016 5, 7); a
    parameter that is only defined for the central corpus is refused for a
    local document rather than silently answered from the central path, and a
    capability only local documents have (their observation history) is
    refused for a central one rather than answered with nothing.
    """


class ForarbeiderCorpusError(CorpusNotFoundError):
    """A published forarbeid that is not in the corpus, or whose file is not its contracted shape.

    A subclass so every tool keeps reporting it as a corpus error. A file
    whose front matter does not state the åndsverkloven § 14 basis and its
    provenance digests is never served as if it did (#1311).
    """


class ForarbeiderRequestError(LovsporError):
    """A forarbeider tool call whose argument cannot name what it asks for (#1311)."""


class ObservedAtError(LovsporError):
    """An ``observed_at`` value that is not an observation instant (ADR-0016 2, 5).

    The observation axis is the instants the authority's website was read
    at. Only an instant with an offset can be placed against those intervals;
    a calendar date could fall on either side of a version change.
    """


class UnsupportedToolCallError(LovsporError):
    """A tool call the served surface does not support (issue #570).

    An unknown tool, an undeclared argument, a wrong type, a null where none
    is allowed or a missing required argument. Each is refused before the tool
    body runs: answering with the argument ignored or coerced would be a
    silent wrong answer — ``observed_at`` dropped from ``get_section`` returns
    today's text as if it were the text observed then.
    """


class UnsupportedSidecarVersionError(LovsporError):
    """A sidecar is stored in a format version this engine does not read.

    Deliberately NOT a ``ValueError``: the search path skips corrupt
    sidecars per-file, and an unsupported version folded into that skip
    would silently shrink the searched corpus (ADR-0005 §3's
    silent-partial-recall failure). An unsupported version means the
    reader is behind the corpus — the fix is updating the engine, never
    ignoring the file.
    """


class MassReembedError(LovsporError):
    """A keyed sync selected more embedding-input repair than the guard allows.

    ADR-0006's mandatory fail-closed guard: the input-hash repair population
    is measured deterministically — document count/fraction AND token
    workload — before any provider call. A wholly unannotated corpus, a broad
    transformation drift, or mass old-writer field-stripping all land here
    instead of silently spending the embedding budget. When the large repair
    is genuinely intended, re-run with the explicit operator override.

    The sync publishes the text without the refused vectors
    (``lovspor.sync.vector_supply``). This error ends the run only when the
    source changed its format and not the law (``lovspor.sync.source_change``).
    """


class MassRemovalError(LovsporError):
    """A sync would remove more of a dataset than the safety threshold allows.

    A valid-but-empty or truncated upstream tarball makes every document
    in that dataset look removed. Rather than delete them all (and let the
    scheduled workflow auto-push the wipe), the sync aborts. When a large
    removal is genuinely correct, re-run with a higher removal ratio.
    """


class ObservatoryError(LovsporError):
    """Base for the local-law temporal observatory (ADR-0010).

    A separate branch of the hierarchy because the observatory is a separate
    collection trust domain: it may fail, retry and hold uncertain material
    without any of that reaching the deterministic central pipeline.
    """


class StorageBoundaryError(ObservatoryError):
    """Observatory storage was pointed inside a repository it must stay out of.

    ADR-0010 §5 places raw observed artifacts and the observation log outside
    the engine repository and outside the public ``lovverk`` corpus: observed
    material is evidence that specific bytes were retrievable, not law, and
    nothing promotes it into a published corpus by accident of where it was
    written. Enforced with a path check rather than documented, because a
    convention is not a boundary.
    """


class StorageUnavailableError(ObservatoryError):
    """The archive could not take a write: its root is gone, or a write under it failed.

    The archive lives on external storage (ADR-0010 §5), so a volume that goes
    away mid-run is an ordinary event. It is never answered by creating the
    root again: on 2026-10-04 the blob writer's ``mkdir(parents=True)`` walked
    up and tried to recreate ``/Volumes/T7`` under a running sweep, and on a
    writable parent the same walk would have started a second, partial archive
    (issue #534). The sweep ends on this error and says so.
    """


class LogIntegrityError(ObservatoryError):
    """The observation log or its blob store is not in an auditable state.

    Raised for a torn or malformed log line, and for a payload whose bytes do
    not hash to the SHA-256 its record claims. Both mean the append-only
    evidence is untrustworthy at that point, which ADR-0010 §7 treats as a
    failure to surface rather than a record to skip.
    """


class TombstonedArtifactError(ObservatoryError):
    """Capture tried to re-store bytes that a tombstone retired.

    A tombstone under ADR-0010 §7 records a removal made on legal, privacy or
    comparable grounds. The source usually keeps serving the same bytes
    afterwards, so an ordinary re-crawl would restore exactly what was
    removed — silently, and with a fresh observation record making it look
    routine. Capture is refused instead; putting the bytes back has to be a
    deliberate act, not a side effect of the next crawl.
    """


class CorrectionRefusedError(ObservatoryError):
    """A correction of the observation log was refused before anything was written.

    ADR-0015 lets an operator correct a filed record's attribution only when
    the register already supports the corrected one, and never over a
    half-written correction that says something else. Refusing is the
    validator a hand edit of the log would have skipped.
    """


class SourceNotActivatedError(ObservatoryError):
    """A source was used for capture without a recorded access-policy check.

    ADR-0010 §4 separates eligibility from activation: an official municipal
    or fylkeskommune site is an eligible capture source, but fetching it
    requires a recorded per-source check of ``robots.txt``, site terms and
    crawl constraints.
    """


class RobotsUnreadableError(SourceNotActivatedError):
    """The live ``robots.txt`` could not be read inside the cleared domain.

    Raised by ``activate-source`` (issue #449) when the file is unreachable,
    answers 5xx, redirects off the cleared domain, or redirects more than five
    times. A subclass because the answer is the one every activation refusal
    gives: a crawl policy nobody could read is no evidence the rate is polite.
    """


class RateBelowCrawlDelayError(SourceNotActivatedError):
    """The recorded ``rate_limit_seconds`` is below the site's own ``Crawl-delay``.

    ``docs/operations.md`` requires the rate to honour the delay; until issue
    #449 that rested on a reviewer reading the file by eye.
    """


class AmbiguousSourceError(SourceNotActivatedError):
    """More than one activated source covers the host being fetched.

    A subclass, because every existing handler reads this exception as "do not
    fetch that" and that answer stays right. Distinct, because the two say
    different things to an operator and want different handling: an
    unactivated source is a step not yet taken, while this is a register that
    cannot say which authority publishes a host — and an archive whose whole
    claim is that specific bytes came from a named authority must not resolve
    that by sort order.

    It happened. `4202 Grimstad` carried `arendal.kommune.no`, the same domain
    as `4203 Arendal`, and the lowest id won every time: 5,980 observations of
    Arendal's site were filed under Grimstad, while Grimstad itself was never
    fetched once and every pass over it reported success (issue #215).
    """


class StaleSourceError(SourceNotActivatedError):
    """The register no longer answers for this URL the way the run bound it.

    A subclass for the same reason ``AmbiguousSourceError`` is one: every
    existing handler reads this family as "do not fetch that", and that answer
    stays right. Distinct, because this one is about *time* rather than about
    the register's shape — the row was good when the run bound itself to it and
    is not the row on disk now.

    It happened, and #215's fix did not cover it. `4202 Grimstad` carried
    `arendal.kommune.no`; the owner repaired the row on 2026-09-03 at 07:20:44.
    The sweep already running had loaded the register once, at the start, and
    ran for 141 hours — so it kept filing under the row it remembered, and 669
    further observations of Arendal's site landed under authority 4202 after
    the repair, taking the misattributed body from 5,980 to 7,872 (issue #221).

    Refusing is the recoverable outcome and writing is not: nothing in this
    engine rewrites ``authority_id``, and nothing appends a tombstone.
    """


class PromotionError(LovsporError):
    """Base for promoting observed local regulations into ``lovverk`` (ADR-0016).

    Its own branch: promotion reads the observatory's archive and writes a
    corpus, and a refusal here must never read as a capture or sync failure.
    """


class UnreadableSourceError(PromotionError):
    """Captured bytes that the extractor's readers cannot turn into text.

    Raised by a reader and turned into a counted hold by the extractor — the
    artifact stays in the archive, unpublished, never silently skipped.
    """


class PromotionRenderError(PromotionError):
    """A local regulation the renderer refuses to write as asked.

    The inputs disagree with each other (a content hash that is not the text's)
    or the output would break the dataset's contract (an NLOD mention).
    """


class PromotionRefusedError(PromotionError):
    """A promotion the command refuses to carry out, with the reason.

    Not a hold: a hold is a property of the source (its text, its identity)
    and is recorded and counted. A refusal is about the request — no human
    approval, an artifact the archive cannot name unambiguously, a corpus path
    that is not a ``lovverk`` checkout — and nothing is written or recorded.
    """


class DecisionLogError(PromotionError):
    """The promotion decision log does not read to its end.

    The log is append-only evidence of human decisions (ADR-0016 4c); a line
    skipped because it does not parse could be the ``reject`` that keeps an
    artifact out of the corpus.
    """


class ClassifierOutputError(PromotionError):
    """The classifier's output file does not read to its end (ADR-0016 4b, S8).

    A row skipped because it does not parse could be the one candidate a
    batch should have counted, so the file is refused whole, never read past.
    """


class InnsynError(LovsporError):
    """Base for the offentleglova request workstream (issue #509)."""


class InnsynRecordError(InnsynError):
    """A file of the innsyn workspace does not read to its end, or is not its shape.

    The request ledger and the recipient directory are append-only evidence
    of letters sent and answers received; a line skipped because it does not
    parse could be the answer that closes a request or the address it went to.
    """


class InnsynRefusedError(InnsynError):
    """A recording the ledger refuses, with the reason; nothing is written.

    A transition on a request the ledger does not hold, a second send of one
    request, or an address without evidence would each put a fact in the
    ledger that no letter or answer supports.
    """


class InnsynSendError(InnsynError):
    """The SMTP server did not take a letter, or could not be reached securely.

    The run stops at the first such letter and records nothing for it: a
    request is in the ledger only once the server accepted the message.
    """


class EmbeddingCacheError(LovsporError):
    """A durable embedding-cache entry was refused, or the store cannot be used.

    Never a cache miss: a refused entry stops the run (#802 design §5.4).
    Paying for a replacement silently would hide whatever wrote the bad entry
    and turn a cache defect into unbounded spend, the #790 failure mode. The
    message names the key and the failed check, never vector values, document
    text or credentials. Recovery is an operator action: invalidate the named
    key, or turn the cache off.
    """


class EmbeddingCacheExpiredError(EmbeddingCacheError):
    """A cache entry is older than the retention and was refused, not ignored.

    Prune is the supported way to remove expired entries; reading one is a
    refusal so that retention is enforced in one visible place.
    """


class EmbeddingCacheStorageError(EmbeddingCacheError):
    """A paid unit could not be persisted, so the run stops before paying again.

    The cache's promise is that a completed paid unit is durable before the
    next request is sent. A store that cannot write breaks that promise, and
    continuing would spend money the next run must spend again.
    """


class EmbeddingCacheConflictError(EmbeddingCacheError):
    """The local copy of a cache key holds a different value than the remote winner.

    With the remote store on, the first value committed in the bucket is the
    key's only value (#802 design §8.1). A local entry that differs was written
    outside that protocol: while the remote store was off, or by hand. The sync
    stops, both copies are kept, and the owner chooses which value to keep with
    the admin tooling. The sync never resolves a conflict by overwriting.
    """


class EmbeddingBudgetError(LovsporError):
    """A keyed sync reached its embedding token budget and buys nothing more (#790).

    Raised before the request that would cross ``LOVSPOR_EMBEDDING_TOKEN_BUDGET``
    is sent, so the budget is a ceiling on spend, not a report after it. The rest
    of the run is published without vectors.
    """


class EmbeddingUnavailableError(LovsporError):
    """The configured embedding adapter cannot start, so nothing can be embedded.

    Its tokenizer reads a vocabulary file that is fetched on first use; without
    it no request can be sized or sent. A sync publishes the text without
    vectors, and the MCP server serves every tool but ``semantic_search``.
    """


class EmbeddingResponseError(LovsporError, RuntimeError):
    """The provider answered a paid embedding call with vectors the sidecar cannot hold.

    Not the API's contract, a wrong shape or non-finite values: the document's
    sidecar is not written, so no half-valid file is published (#919
    changed-fragment path). Also a ``RuntimeError``, which is what the adapter
    raised for a broken answer before the failure had a name.
    """


class RegjeringenFetchError(LovsporError):
    """An explicit-list fetch of regjeringen.no pages was refused (#738).

    Carries a machine-readable ``reason`` (``url_not_allowed``,
    ``robots_unreadable``, ``out_not_private`` …) and a ``detail``, so the CLI
    prints ``refused: <reason>: <detail>`` like every forarbeider command.
    """

    def __init__(self, reason: str, detail: str) -> None:
        super().__init__(f"{reason}: {detail}")
        self.reason = reason
        self.detail = detail


class StortingetFetchError(LovsporError):
    """An explicit-list fetch of data.stortinget.no XML was refused (#1373).

    Carries a machine-readable ``reason`` (``url_not_allowed``,
    ``robots_refused``, ``out_not_private`` …) and a ``detail``, so the CLI
    prints ``refused: <reason>: <detail>`` like ``forarbeider-fetch``.
    """

    def __init__(self, reason: str, detail: str) -> None:
        super().__init__(f"{reason}: {detail}")
        self.reason = reason
        self.detail = detail
