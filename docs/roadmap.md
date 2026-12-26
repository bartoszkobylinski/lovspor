# Roadmap — strategic options after Sprint 8

> **Historical.** The current roadmap is [`ROADMAP.md`](../ROADMAP.md) at the repository root; this file is kept as the 2026-04 option catalogue and its later annotations.

> **Strategic options under evaluation.** This document is not a commitment. It is a structured menu of directions to argue against during sprint planning, written 2026-04-29 immediately after Sprint 8 closeout (PR #35 merged). It complements [`decisions.md`](decisions.md), which logs decisions actually made.

> **Direction superseded 2026-07-30 (open infrastructure).** The 2026-07-14 commercial-pivot note below, and every "paid remote service as the primary product" statement in this file, are **historical record**. The accepted current direction (logged in [`decisions.md`](decisions.md) §1) is open infrastructure: engine public under **AGPL-3.0** (relicensed from MIT on 2026-08-12, `decisions.md` §18), [`lovverk`](https://github.com/bartoszkobylinski/lovverk) public under its NLOD 2.0 / CC0 boundary, the core independently runnable. The hosted MCP endpoint is an optional operated access layer; optional paid hosting/support/integration may exist but must not restrict the open core. Engine publication is in progress (`docs/publication-plan.md`). The catalogue and shipped-work notes below are preserved unchanged as history.

> **Commercial priority changed 2026-07-14** *(historical — superseded above)*. The option catalogue below is preserved, but its previous priority ordering is superseded by the Hosted Lovspor MCP pivot. Sprint 12 now focuses on turning the existing local read-only MCP into a paid remote service. Structural depth, domain expansion, and local distribution remain candidate follow-ups rather than the immediate plan.

> **This document predates the observatory (2026-08-25).** It was written after Sprint 8 and
> reviewed against a corpus-and-MCP project. The active line of work since 2026-08-18 is the
> **local-law observatory** (ADR-0010) — capturing municipal and county sources that Lovdata's
> API does not serve — and it appears nowhere in the option catalogue below, because it did not
> come from it. It arrived through `lovspor-notebook` issue #76. The catalogue's classes A–G
> remain a menu of directions, and **nothing new has been selected from it since 2026-05-18**;
> treat its "Recommendation" ordering as unreviewed rather than current.

---

## Where the project stands today

### Engine (`lovspor`)
- Downloads `gjeldende-lover` and `gjeldende-sentrale-forskrifter` from Lovdata's NLOD 2.0 public-data API.
- Safely extracts XML members (XXE + billion-laughs blocked via lxml `safe_parser`; tar path traversal blocked by streaming members with `extractfile()` — never `extractall()`/`extract()`; decompression bombs bounded by a per-member size cap).
- Deterministic SHA256 over normalized XML.
- Deterministic Markdown rendering (frontmatter + body), stamped with a `RENDERER_VERSION` (currently 10).
- Change detection: new / changed / removed / unchanged + rename detection.
- Per-document conventional commits (`add(lov):`, `update(forskrift):`, `rename(...)`, `remove(...)`).
- Per-act history (`history/<slug>.{json,md}`) extracted via `git log --follow`.
- Per-dataset `INDEX.md`.
- Self-healing migrations (Sprint 4 slug, Sprint 5 history, Sprint 8 `eu_basis`) plus renderer-version self-healing: a renderer bump re-renders stale documents on the next syncs, rate-limited so one bump never rewrites the whole corpus at once.
- Upstream-drift tolerance: unknown Lovdata API fields no longer take the sync offline — they are accepted, surfaced, and auto-filed as a GitHub issue. Documents Lovdata serves as an error notice are withheld rather than published as placeholder text.
- Atomic corpus writes (manifest, documents, history) so a crashed sync cannot leave a half-written corpus.
- Daily 04:00 UTC scheduled sync via GitHub Actions; CI matrix across Python 3.12 / 3.13 / 3.14.
- Test suite counted from the tree rather than restated here, because this line has drifted before: **3,107 `def test_` in `tests/unit` + 95 in `tests/integration`** (`git grep -c 'def test_' main`, 2026-08-25). pytest reports more than that — parametrised cases each count once — and CI is the live figure. Coverage gate ≥ 90% on changed files.
- Every PR runs the agentic pipeline (`docs/agentic-ci.md`): fast-ci, an independent Codex test author, and a deterministic PR-scoped mutation gate with automatic remediation.

### Corpus (`lovverk`)
- Norwegian acts and central regulations rendered to Markdown — **5,878 current documents** as reported by the MCP `corpus_status` tool against the 2026-08-19 manifest. The count moves with every sync; each dataset's `INDEX.md` and `corpus_status` are the live sources, and this line is a dated snapshot, not a figure to maintain.
- Full git history, exposed since Sprint 10 through the time-machine tools below.
- Manifest as the single source of truth for change detection.

### MCP server (16 tools)
| Tool | Purpose |
|---|---|
| `get_law` | full Markdown of an act |
| `get_law_at` | full Markdown as of a target date — time-machine via `git log --follow` (Sprint 10) |
| `list_law_versions` | dates of distinct content versions, oldest-first (Sprint 10) |
| `diff_law_versions` | section-by-section diff of an act between two dates (Sprint 10 B2) |
| `get_section` | one `§` with parent chapter + validated `cross_references` |
| `list_sections` | an act's table of contents: every `§` id + heading |
| `get_law_history` | structured change events |
| `list_recent_changes` | sorted by `last_changed` |
| `search_laws` | slug + title metadata search |
| `search_body` | full-text body search, lazy ~270 MB index |
| `semantic_search` | top-K cosine over per-section embeddings (Sprint 9) |
| `validate_citation` | structured validation guard for citations |
| `verify_quote` | verbatim-quote anti-hallucination check (Sprint 9) |
| `get_eu_basis` | Norwegian act → CELEX list |
| `search_eu_implementations` | CELEX → list of acts |
| `corpus_status` | freshness / staleness signal |

### Observatory (ADR-0010) — the active build

Municipal and county regulations (*lokale forskrifter*) are Norsk Lovtidend avd. II, which
Lovdata's `publicData` API does not serve, and Lovdata's own compiled version is §43-blocked.
The observatory captures them from each authority's own site instead. ADR-0010 is Accepted
(`lovspor-notebook` PR #83, owner decision 2026-08-18); governance is closed and the ADR is not
edited by hand.

What is on `main`:

- `src/lovspor/observatory/` — `model`, `storage`, `log`, `registry`, `fetch`, `discovery`,
  `freshness`, `commands`.
- CLI: `register-source`, `activate-source`, `update-source`, `replace-source-domain`,
  `record-verdict`, `sources`, `discover`, `capture`, `capture-all`, `nightly`, `verify`,
  `repair`, `status`.
- **Every sweep records itself** in `sweep-runs.jsonl` beside the registry — process telemetry,
  not an observation — because the observation log cannot answer whether the sweep ran at all: a
  sweep that never started leaves no trace in it by construction. `status` reads that back and
  exits non-zero when no sweep has *begun* inside the deadline, so the same command serves a
  monitor. The observation SLA is stated once, as a value: 24h target, 36h alert deadline.
- **Three gates before every request** (ADR-0010 §2/§4/§7): activation, a *live* read of
  `robots.txt`, and a per-host rate limit. A refusal is **written to the log**, because the log
  has to be able to prove compliance, not just record successes.
- **Redirects are followed only inside the cleared domain** (max 3 hops), and each hop runs the
  full gate sequence again. A redirect that leaves the domain stops the crawler — see #166 for
  the registry-side consequence.
- **Storage is a validated type, not a convention.** `ObservatoryRoot` refuses a path inside the
  engine repo or the corpus, so observed bytes cannot reach a published repository by accident.
  The archive lives outside git entirely (ADR-0010 §5); nothing about it is committed.
- **The observation log is append-only and fsynced per record**, and a failure is a record, not a
  gap: "this endpoint was not retrievable at that time" is evidence.
- **`freshness` declines work one-sidedly.** A sitemap's `lastmod` may only ever *skip* a fetch,
  never assert that a page is current, and every ambiguity resolves toward fetching — a wasted
  request costs one request, a wrongly skipped page costs an observation window that cannot be
  recreated.
- Politeness is honest: the `User-Agent` names the project and links to a page explaining how to
  block it (ADR-0010, `https://lovspor.no/observatory/`). Requests are never disguised as a
  browser.

What is **not** there yet: **nothing schedules the sweep** — the telemetry and the SLA exist,
the launchd job, the storage preflight and the remote dead-man switch do not (#167); discovery is
sitemap-only, so a source without one captures nothing (#151); a source whose site has moved to
another domain has no safe migration path (#166); and a bootstrap lane that exhausts its round
cap exits silently, so a truncated municipality reads as complete (#172).

The register is operator-maintained and every activation requires a recorded human
access-policy check; `lovspor observatory sources` lists what is registered and what is active.

### Positioning
Parity-or-better with the polish-law-mcp ecosystem (Ansvar, numikel, janisz). The only Norwegian-law MCP server. 16 tools versus their ~13, with Sprint 9 closing the semantic-search gap and adding a four-layer grounding and verification path (`semantic_search` → `get_section` + `cross_references` → `verify_quote` → `validate_citation`), and Sprint 10 adding a git-history time-machine set (`get_law_at`, `list_law_versions`, `diff_law_versions`) that no other corpus-MCP can match because none of them version their corpus through git.

---

## Commercial pivot — Hosted Lovspor MCP (decided 2026-07-14; superseded 2026-07-30)

> **Historical record.** This section describes the July 2026 closed-product direction, which was superseded by the open-infrastructure decision (see the note at the top and `decisions.md` §1). The shipped technical work below stands; the business framing does not.

The primary product is now a **paid remote MCP service for grounded conversations about Norwegian law**, not a locally distributed Python package. A user connects Lovspor to an MCP-capable AI client and can ask about current provisions, available historical revisions, exact changes, EU/EEA relationships, and citations without installing the engine or cloning the corpus.

The product promise is deliberately narrower than "no hallucinations": Lovspor supplies current, versioned legal text and machine-checkable evidence, while the AI client remains responsible for interpreting that evidence. Public language should say **grounded answers with verifiable citations**, never guarantee that an LLM cannot make a mistake.

### Product boundary

- `lovverk` remains public under NLOD 2.0 as the auditable corpus and provenance layer.
- The engine and hosted service remain private while the commercial direction is evaluated. *(Superseded 2026-07-30: the engine is intended public under MIT; the repository stays private only until publication-readiness work completes.)*
- The previously published MIT releases `0.2.0`–`0.3.0` were removed from PyPI on 2026-07-14. Copies already obtained remain governed by their original licence; future hosted-service code is not distributed through PyPI.
- Local stdio remains useful for development, tests, and operations, but is no longer the primary consumer distribution model.
- Monitoring and alerts remain possible follow-up products. They do not replace the core MCP experience.

### Sprint 12 — Hosted MCP foundation (active priority at the time; technical items remain valid under the open model)

1. **Remote transport — SHIPPED (transport only).** `lovspor mcp-http` exposes the existing read-only tool surface over the MCP Streamable HTTP transport; stdio remains the development path. Tool bodies are offloaded to worker threads (the SDK calls sync handlers inline on its event loop, so one slow call would otherwise stall every client) and the corpus indices are warmed at startup (a cold build holds the reader's cache lock for seconds). `/healthz` and `/readyz` probes included. **Bearer auth and per-credential quotas enforced (item 3); the TLS/deploy recipe (`deploy/digitalocean/`, Caddy) was deployed 2026-07-18** — the service is live at `https://lovspor.no/mcp`. The app still binds localhost; TLS terminates in Caddy in front of it.
2. **Hosted corpus runtime.** Run against an automatically refreshed `lovverk` clone, with health/readiness checks and an operator-visible freshness signal.
3. **Access control — SHIPPED; deployed 2026-07-18.** Revocable beta credentials, per-credential quotas, rate limiting, and in-memory usage counters are enforced against manually issued tokens, behind Caddy-terminated TLS on a dedicated droplet. Self-service OAuth (WorkOS AuthKit) **shipped and enabled in production 2026-07-21**, verified end to end: WorkOS issues audience-bound RS256 JWTs, lovspor verifies them, and both Claude Code and the Claude Desktop connector complete the flow and call tools successfully. Remaining before a broad launch: **signup gating** — at the 2026-07-21 go-live verification, AuthKit registration accepted new sign-ups (self-register → default quota, no payment or approval step); whether it accepts them at any given time is an operator-side WorkOS tenant setting, and deliberate gating remains unimplemented — plus usage metering and item 9. *(**Update 2026-09-26 — owner decision, #343:** the hosted instance now runs opaque-token mode only; the AuthKit variables there are intentionally empty and hosted OAuth is not to be restored. The 2026-07-21 enablement above is kept as history; the feature stays supported for self-hosted instances.)* *(**Update 2026-09-30 — owner decision, supersedes #343:** hosted OAuth is enabled again on the hosted instance, alongside opaque tokens. Verified live that day: RFC 9728 discovery answers 200, and a Claude.ai connector (Dynamic Client Registration) and a ChatGPT developer-mode connector both logged in over OAuth and called tools. Signup gating and metering remain outstanding as above.)*
4. **Grounded research workflow.** Evaluate a high-level `research_law` tool that returns an evidence bundle: matched sections, exact quotes, corpus revision, validation results, and source links. Preserve the 16 lower-level tools for composability.
5. **Trust layer.** Promote per-section Lovdata deep links (F1) and extend evals to measure tool selection, citation validity, quote fidelity, temporal-boundary handling, and unsupported-claim behaviour.
6. **Client adoption.** Publish connection instructions and tested examples for supported AI clients, plus a short comparison showing an ungrounded answer versus a Lovspor-grounded answer.
7. **Operational hardening.** Add deployment automation, timeouts, abuse controls, availability monitoring, backup/recovery, and a privacy policy that avoids retaining full legal queries by default. *(#478: a failed `lovspor-fetch-corpus`, `lovspor-publish` or `lovspor-site-drift` unit now posts an alert to an operator-set webhook — `deploy/digitalocean/README.md` § Failure alerts. External availability monitoring of `/mcp` is still outstanding.)*
8. ~~**Commercial layer after company formation.** Add billing, subscriptions, self-service accounts, and production OAuth after the beta proves recurring use.~~ **Dropped 2026-08-06** — no commercial layer is planned; the hosted endpoint stays a free operator-provisioned convenience (`decisions.md` §17). Item kept in place, struck, so the numbering the entries above and below refer to still resolves.
9. **Observability for the auth boundary — NEXT UP.** The hosted server currently logs nothing about *who* connected or *why* a request was refused, which made the 2026-07-21 go-live far harder than it needed to be. Three separate failures that day were indistinguishable in the journal, each presenting only as a bare status code:
   - a client that never obtained a token, versus one whose token was rejected — both are `401`, because `verify_token` returns `None` identically for a bad signature, wrong issuer, wrong audience, expired token, missing claim, or unreachable JWKS;
   - which client was connecting — established only by running `whois` on the source IP, and that trick dies as soon as a second user exists, since every claude.ai connector call arrives from Anthropic's IP space rather than the user's;
   - the `421` host-check failure, diagnosable only because the SDK happened to emit its own warning.

   Add, without ever logging a token: the **reason** on auth rejection (WARNING); the **authenticated identity** (`workos:<sub>` or credential label — the same key quota is charged against); and **`clientInfo.name` + version** from the `initialize` handshake, which names the client directly instead of inferring it. Keep the client-facing 401 exactly as generic as it is now — detail belongs in the journal, not in the response.

   Related and also outstanding: the SDK's DNS-rebinding host check is currently satisfied by a **stopgap `header_up Host` rewrite in the Caddyfile**, which makes the guard trivially true rather than configuring it. The real fix passes `allowed_hosts=[public host]` to FastMCP, which requires `public_url` to become a general "where this server is served from" setting rather than half of the OAuth pair.

### Deferred, not rejected

Until the hosted beta is usable, do not start AST, Høyesterett ingestion, FTS5, Docker, a broad web UI, or multi-jurisdiction work. Every option remains documented below and can be promoted when beta evidence shows that it removes a real adoption or answer-quality constraint.

Local regulations are **not** in this deferred list: they are active work. Lovdata `publicData` does not serve them (Lovtidend avd. II; see D-API-1 → D-DIRECT-6 below), so the only route is capturing municipalities' own publications, and every day not captured is history that cannot be backfilled. The observatory (ADR-0010, lovspor-notebook) has captured since 2026-08-19 and runs nightly; since #348/#504 it fetches only paths that name a regulation. Captured is not yet corpus: classification, the identity model and promotion into lovverk and the MCP are open (lovspor-notebook #139).

---

## Known gaps

### Domain coverage

Grouped by source availability (restructured 2026-05-18 — see Class D for execution detail and "Currently out of scope" for the §43 reasoning behind the blocked items).

**In Lovdata's `publicData` API — pipeline work only:**
- **`gjeldende-lokale-forskrifter`** — ⚠️ **NOT in the `publicData` catalogue** (verified 2026-07-18): municipal + county regs are Norsk Lovtidend avd. II, which this API doesn't serve. **Moved to D-DIRECT-6** (direct municipal sourcing; Lovdata's compiled version is §43-blocked). ~37k docs at full scope. **This is now the observatory** (ADR-0010, above) — the only D-class entry with code on `main`, and it reached that state from `lovspor-notebook` #76 rather than through this catalogue.
- **`historiske-lover`** — repealed acts, for "what was the law in 2015?" questions the time-machine can't reach. ⚠️ **NOT in the live catalogue as of 2026-07-18** — availability unconfirmed.
- **`lovtidend-avd1-{year}`** — official change announcements (Norwegian Federal Register equivalent). Explains *why* a law changed, complementing our existing change-detection.
- **Sami-language datasets** — northern Sami, Lule Sami translations of selected acts.

**Outside Lovdata, on the source publisher's own site — new fetcher per source, legally clean:**
- **`domstol.no` — Høyesterett decisions 2004+** (~3k docs, ~100–150/yr). State-published, no Lovdata middleman, no §43 problem. Apex precedent only; ~5–10% of full case-law need.
- **`stortinget.no` API** — parliamentary records (saker, voteringer, komitéinnstillinger). Documented JSON API, 100 req/min. Enrichment overlay rather than primary corpus.
- **`stortinget.no` + `regjeringen.no` — forarbeider** (NOU, Ot.prp., Prop. L, Innst. S). The legislative-intent goldmine. PDF-heavy.
- **`eur-lex.europa.eu`** — resolve existing `eu_basis` CELEX identifiers to actual EU directive text. Closes the loop on EU-implementation acts.
- **Specialized administrative tribunals** — Datatilsynet, KOFA, Markedsrådet, Konkurransetilsynet, Finanstilsynet rulings + guidance. Per-institution, varies wildly.

**Partial — published subset only:**
- **Lagmannsrett (appellate) decisions** — sporadic individual high-profile rulings on `domstol.no/<court>/`. No systematic collection outside Lovdata.
- **Tingrett (district) decisions** — almost none published openly. Practically inaccessible as a corpus.
- **Specialized courts** (Arbeidsretten, Trygderetten, Riksrett) — per-institution sites with varying transparency.
- **English translations of Norwegian law / Høyesterett decisions** — partial coverage on domstol.no and individual ministry sites; full collection is Lovdata-Pro-only.

**Legally blocked by Lovdata §43 (database right) — see "Currently out of scope":**
- Lovdata's full `domsregister` (appellate + district + specialized, all courts).
- Lovdata's editorial layer (headnotes, sammendrag, stikkord, prejudikat-classification, cross-reference networks).
- Pre-2004 Høyesterett full decisions held only in Lovdata's collection.
- Lovdata's commentary (kommentarutgaver, Lovdata Pro).

### Structural depth
- **No AST.** The corpus is raw Markdown; there is no structured graph of `Lov → Kapittel → Paragraf → Ledd → Bokstav → Punkt`. Each tool parses text ad-hoc with its own regex (`get_section`, `validate_citation`). This compounds badly as more tools are added.
- **No cross-reference graph.** Norwegian acts cite each other constantly ("jf. § 5-12 i skatteloven"), but those edges are not extracted. No `get_inbound_references(slug, section_id)`.
- **No definitions index.** Most acts contain "I denne loven menes med..." — a goldmine for AI consumers — but the terms are not extracted.
- **No forskrift→lov mapping.** Each forskrift is issued under specific legal authority encoded in the source XML; this relationship is not exposed.

### Search quality
- **Substring matching only** in `search_body`. A search for `"kryptovaluta"` misses `"virtuell valuta"` — both terms appear in Norwegian tax guidance for the same concept. No tokenization, no Norwegian morphology (Norwegian inflects heavily — `skatteyteren` / `skatteytere` / `skatteyterne` is one term), no BM25 ranking. (Sprint 9 added `semantic_search` for cross-vocabulary matching, which addresses this from a different angle but does not replace BM25 / morphology for keyword queries.)
- **~270 MB body index in RAM** for ~5,900 docs — measured 2026-07-29 (113,457,896 characters; ~209 MB of strings, ~270 MB peak RSS while loading, four runs across two machines spanning 247–280 MB). This line claimed 45 MB until then. That figure was never a measurement: it is the arithmetic in `decisions.md` (§ *In-memory body index*, 2026-04-28) — `4500 docs × ~10 KB each` — which counts raw text bytes and ignores the overhead of the Python string objects the index actually holds. The corpus has since grown to 5,913 documents.

  The old projection of "~500 MB once local regulations are added" is not recoverable as stated — its original multiple was never written down — but it is bounded by today's measurement and the ~37k local-regulation figure in **D-DIRECT-6** below. Scaling naively by document count: locals alone ≈ `37,000 / 5,913 × 270 MB` ≈ **1.7 GB**; the combined corpus ≈ **2.0 GB**. Crude, since local regulations are shorter than acts on average, but it establishes the order of magnitude, and ~500 MB is not it. **D-DIRECT-6 already says "a 2–4× corpus; would trigger a droplet resize (4–8 GB)"** — so this line has been contradicting its own follow-up entry, not merely lagging behind a measurement. No SQLite FTS5 fallback.
- **No reranker on `semantic_search` results.** Top-K is raw cosine similarity; a domain-tuned reranker (cross-encoder) could filter "close-but-wrong" matches further. Deferred until eval shows a need.
- **No fuzzy slug match.** Callers must hit the canonical slug exactly.

### Operational
- **Diff tool — SHIPPED (Sprint 10 B2).** `diff_law_versions(slug, date_a, date_b)` returns a section-by-section diff between two dates — unique to this project, since competitors lack the git-based architecture. Built on the B1 time-machine (`get_law_at` + `list_law_versions`).
- **No quality monitor.** Whether every cross-reference in body text resolves to a real act is unknown.
- **No corpus signing.** The manifest could be GPG-signed. Useful once `lovverk` becomes a trust anchor for downstream consumers.
- **The observatory has no scheduler.** The 24h SLA and the per-run record shipped in #170; what
  is still missing is anything that *fires* the sweep — no cron, no timer, no wrapper. **#167**
  covers the rest: a launchd job on the machine holding the archive, a hard storage preflight that
  fails rather than falling back to the internal disk, and a *remote* dead-man switch — remote
  because a watchdog on the same machine cannot notice that the machine is off.
- **A capped bootstrap lane is silent (#172).** The lane stops a municipality on `DONE`,
  `REFUSED` or `BLOCKED`, each of them announced — but exhausting the 80-round cap announces
  nothing. Seven sources have already stopped that way, Bergen among them, and each reads as
  complete while being truncated. This is #151's silent zero one level up: there a source
  captured nothing and looked fine; here it captured most of itself and looks finished.
- **Observatory discovery is sitemap-only (#151).** A source that publishes no sitemap captures
  nothing, which at fleet scale reads identically to a source that published nothing.
- **A source that moved domains — CLOSED (#166).** `replace-source-domain` moves the domain,
  withdraws the clearance and records the decision in `source-events.jsonl`; the access-policy
  check is now bound to the domain it was performed for, so a hand-edited `canonical_domain`
  is refused rather than silently authorising traffic to a host nobody reviewed. What is still
  open is surfacing an observed cross-domain redirect as a migration candidate, so an operator
  learns about it from `sources` rather than from the log.

### Distribution
- **PyPI local distribution — WITHDRAWN 2026-07-14, RESUMED 2026-08-03.** Versions `0.2.0`–`0.3.0` shipped, then were removed when the engine moved to a private hosted-service strategy. Distribution resumed with the open-infrastructure publication: `0.4.0` is live on PyPI via Trusted Publishing (`uvx lovspor` / `pip install lovspor` — see `docs/releasing.md`), so this is no longer a gap.
- **No Docker image.** Retained as a future private-deployment or enterprise option, not a current adoption priority.
- **No public docs site** (mkdocs).
- **Hosted MCP endpoint — LIVE since 2026-07-18**, at `https://lovspor.no/mcp`, on a dedicated DigitalOcean droplet with Caddy-terminated TLS (`deploy/digitalocean/`). It runs the Streamable HTTP transport (thread-offloaded tool bodies, startup index warming, health/readiness probes) and requires authentication on every request, with per-credential quotas + rate limiting. Both credential modes are accepted — operator-issued opaque bearer tokens (`lovspor tokens issue`) and hosted OAuth via WorkOS AuthKit for chat-app connectors *(owner decision 2026-09-30, verified live that day with Claude.ai and ChatGPT connectors; supersedes the 2026-09-26 opaque-token-only decision of #343, which had superseded the 2026-08-02 "both active in production" statement)* — and stdio plus `lovspor fetch-corpus` remains the complete path for anyone without a credential.

---

## Options under consideration

Grouped by class. Each entry estimates **leverage** (how much it unlocks), **novelty** (whether competitors already have it), and **effort** (rough size).

### Class A: Structural depth

**A1. Structural AST + table-of-contents tools**
- Parse Markdown into a Pydantic AST: `Lov(chapters=[Kapittel(sections=[Paragraf(...)])])`.
- New tools: `get_law_toc(slug)`, `get_chapter(slug, chapter_id)`.
- Refactor `get_section`, `list_sections`, and `validate_citation` (all currently text-parsing, already shipped) to consume the AST instead of parsing text repeatedly.
- **Leverage:** very high — every later tool builds on the AST.
- **Effort:** high. Norwegian legal structure is irregular: sometimes `§ 1`, sometimes `§ 1-1`, preambles without numbering, "Kap. III" in Roman numerals, appendices ("Vedlegg").
- **Risk:** the parser must be solid; an AST bug breaks every dependent tool.

**A2. Cross-reference graph**
- Scan body text for patterns like "§ N-M i <slug>", "loven § N", "etter forvaltningsloven § N", "jf. § N andre ledd".
- Build a graph: `<doc_id, section_id> → [(doc_id, section_id), ...]`.
- New tools: `get_inbound_references(slug, section_id?)`, `get_outbound_references(slug, section_id?)`.
- **Leverage:** high — surfaces the hidden structure of Norwegian law.
- **Novelty:** unique at section granularity. polish-law-mcp resolves at act granularity only.
- **Effort:** medium. Regex + heuristics; can ship without a full AST.
- **Pitfall:** ambiguous references ("§ 5" inside the same act vs. inside a cited act).

**A3. Definitions extraction**
- Many acts carry a `§ 1-X. Definisjoner` section or "I denne loven menes med..." block.
- Extract: term → definition → source `(slug, section_id)`.
- New tool: `get_definition(term, slug?)`. With no slug, search across all acts.
- Storage: `lovverk/definitions.json`.
- **Leverage:** medium-high. AI consumers asking "what does *forbruker* mean in Norwegian law?" get an authoritative answer.
- **Effort:** medium — pattern matching plus post-processing.

### Class B: Time and version

**B1. Time-machine — SHIPPED in Sprint 10 PR-A (this PR)**
- New tool: `get_law_at(slug, date: ISO)` — walks the file's full `git log --follow` lineage in-process (`--before` cannot be used with `--follow` because it blinds the rename-tracker to pre-cutoff commits) and feeds the matched `(sha, path-at-commit)` to `git show`. Pre-Sprint-4 historical paths (e.g. `lover/nl-19990326-014.md`) are traced transparently from today's slug.
- New tool: `list_law_versions(slug)` — reads the existing `history/<slug>.json` from Sprint 5, filters to `added` / `updated` events (renames skipped — content unchanged), returns oldest-first.
- Implemented as a new `lovspor.timetravel` module + two `CorpusReader` methods + two `@mcp.tool()` decorators. ~150 lines of net new code; reuses Sprint-5 `history/<slug>.json` and the manifest's `markdown_path`.
- End-of-day UTC semantics for `target_date`; future dates are refused with a `ValueError` (typo guard rather than alias to HEAD).

**B2. Diff tool — SHIPPED in Sprint 10 (this PR)**
- New tool: `diff_law_versions(slug, date_a, date_b)` — resolves both dates through the B1 time-machine, then diffs the two versions section by section.
- Output: `{slug, date_a, date_b, resolved_commit_a, resolved_commit_b, summary, sections}`; each added / removed / changed `§` carries a stdlib `difflib` unified diff of its heading and body. Frontmatter is stripped so metadata churn never shows.
- Implemented as a pure `_diff_section_maps` core + a `CorpusReader.diff_law_versions` method + one `@mcp.tool()`, reusing the Sprint-10 `timetravel` resolver (extended to report the resolved commit sha) and the existing section parser. No new dependency.
- **Leverage:** high. Answers "what exactly changed in skatteloven between 2020 and 2024?".
- Date input only for now; version-index input (`version_a`/`version_b` from `list_law_versions`) deferred as a possible follow-up.

### Class C: Search quality

**C1. Semantic search via embeddings — SHIPPED in Sprint 9 (PR #41 → #50, MERGED 2026-04-30 → 2026-05-06)**
- Per-section embeddings via `text-embedding-3-large` (3072-dim, int8-quantized, ~99% similarity preserved at 1/4 storage). Model chosen empirically — beat Norwegian-tuned alternatives by +24% Recall@5 on a 47-query benchmark.
- Storage: per-doc `<dataset>/embeddings/<slug>.bin` files, LSPE binary format. See [`docs/embeddings.md`](embeddings.md). Chosen over monolithic parquet/SQLite because per-doc sharding preserves git diff per-section semantics.
- New tools: `semantic_search(query, dataset?, limit?)` returns top-K with `score` + `citation_hint`; `verify_quote(slug, section_id, quote)` is the matching anti-hallucination guard for verbatim citations; `get_section` response gained a `cross_references` field listing every internal `§ N-M` ref already validated.
- See [`docs/decisions.md` Sprint 9 entry](decisions.md) for the full breakdown including the path-cascade hotfix train (#43-#46) that closed an entire bug class during the migration rollout.

**C2. SQLite FTS5 + Norwegian stemmer**
- Norwegian Snowball stemmer + FTS5 + BM25.
- Replaces the substring scan in `search_body`.
- Tool surface unchanged; results gain real relevance ranking.
- **Leverage:** medium-high. Incremental but real.
- **Effort:** medium. SQLite integration; decide whether the index ships in `lovverk` or is built on the fly.

### Class D: Domain expansion

Restructured 2026-05-18 around source-legality reality (see "Domain coverage" above for the full taxonomy). Three sub-classes:

#### D-API — additional Lovdata `publicData` datasets

Pure pipeline extension. Same engine, same legal posture, same MCP contract. New dataset key + slug-prefix per item.

> **Live catalogue check (verified 2026-07-18 against `publicData/list`):** the API serves exactly four archives — `gjeldende-lover`, `gjeldende-sentrale-forskrifter` (both already ingested), and `lovtidend-avd1-{2001-2025, 2026}`. So the **only** dataset actually addable here beyond the current corpus is **D-API-3 (`lovtidend-avd1`)**. `gjeldende-lokale-forskrifter` and `historiske-lover` were assumed available and are **not in the catalogue** — local regs are moved to D-DIRECT-6, and `historiske-lover` is flagged pending a real `/list` confirmation.

**D-API-1. `gjeldende-lokale-forskrifter` — MOVED to D-DIRECT-6.** Verified 2026-07-18: **not** in the `publicData` catalogue. Local/municipal regs are Norsk Lovtidend **avd. II**; `publicData` publishes only **avd. I**. Lovdata's compiled local-regs collection is §43-protected (see D-BLOCKED), so the viable route is direct municipal sourcing — a D-DIRECT fetcher, not a pipeline toggle.

**D-API-2. `historiske-lover`** — repealed acts. ⚠️ **NOT in the live catalogue as of 2026-07-18** — availability unconfirmed; treat as aspirational until a `/list` check shows it.
- Modest volume. Static — no daily update cadence required.
- Enables "what was the law in 2015?" answers beyond the time-machine's reach (the time-machine can only see commits we have made; repealed-before-corpus laws need this dataset).
- **Leverage:** medium-high. Closes a real query type.
- **Effort:** 1 sprint.

**D-API-3. `lovtidend-avd1-{year}`** — official change announcements.
- Annual tarballs, small.
- Complements existing change-detection: explains *why* a law changed, not *what* it now says.
- **Leverage:** medium. Useful overlay on `list_recent_changes` / `get_law_history`.
- **Effort:** half-sprint.

**D-API-4. Sami-language texts** — northern + Lule Sami.
- Same XML shape as primary law texts; mostly manifest-key + frontmatter extension.
- **Leverage:** low by volume, high by cultural value.
- **Effort:** half-sprint.

#### D-DIRECT — state primary sources outside Lovdata

New fetcher per source (no Lovdata involvement, no §43 risk). Each source has its own format, metadata model, and update cadence — heavier engineering than D-API but legally clean.

**D-DIRECT-1. Høyesterett via `domstol.no`** — apex precedent.
- ~3k decisions 2004→present, ~100–150/yr. HTML + linked PDFs, no documented JSON API; "polite-fetch + cache" pattern.
- New domain model: `case_number`, `panel`, `dissens`, `prejudikat`, `cited_acts`. Decisions are immutable; no change-detection / time-machine machinery needed.
- New MCP tools: `get_decision(case_id)`, `list_decisions_citing(slug, section_id?)`. The latter is unique — linking apex precedent to law sections, no competitor has it.
- **Leverage:** very high. Closes the apex-precedent gap that the project has called "the largest qualitative gap" (the rest of case law sits behind §43; see "Currently out of scope").
- **Novelty:** unique. No other Norwegian-law MCP server has case law.
- **Effort:** 2 sprints (crawl + PDF→Markdown + new domain model + MCP tools).
- **Parked 2026-07-18** as future work, gated on a legal/sourcing feasibility check of `domstol.no` before any build.

**D-DIRECT-2. EUR-Lex CELEX resolution**
- We already extract `eu_basis` as CELEX identifiers (Sprint 8). Fetch the actual directive text on demand.
- EUR-Lex has a public API; legislation is CC0-equivalent.
- New MCP tool: `get_eu_text(celex)` or expand `get_eu_basis` to return text inline.
- **Leverage:** high for users working with EU-implementation acts (GDPR, NIS2, eIDAS, AI Act).
- **Effort:** 1 sprint.

**D-DIRECT-3. Forarbeider** — Ot.prp., NOU, Prop. L, Innst. S.
- Mixed sources: `stortinget.no` API for some metadata, `regjeringen.no` for NOUs as PDFs.
- Heavy PDF→text work. Cross-linking forarbeider→acts requires a slug-resolution layer.
- **Leverage:** high for serious legal research (legislative intent), niche otherwise.
- **Effort:** 2–3 sprints. (Previously listed as "out of scope — niche" — moved into D-DIRECT after the 2026-05-18 source audit clarified the engineering is real but the legal path is clean.)

**D-DIRECT-4. `data.stortinget.no`** — parliamentary records.
- Documented JSON API, 100 req/min.
- Enrichment overlay: which parties voted how on a given act, on what date, with what dissent.
- **Leverage:** medium. Adds political-context layer to existing acts.
- **Effort:** 1 sprint.
- **Annotation (proposed 2026-11-02; approved by the owner on 2026-11-06 as ruling D10, lovspor-notebook #162 and ADR-0019):** superseded in scope by ADR-0017 (votes stay in Politik); see `docs/decisions.md` §2.

**D-DIRECT-5. Specialized administrative tribunals**
- Datatilsynet, KOFA, Markedsrådet, Konkurransetilsynet, Finanstilsynet — each has its own site, PDFs, varying transparency.
- Demand-driven: ship one when a real user surfaces an ask for that domain.
- **Leverage:** specialist value per industry.
- **Effort:** 1 sprint per institution.

**D-DIRECT-6. Local/municipal regulations (`lokale forskrifter`)** — moved here from D-API-1 (2026-07-18).
- **Not** in Lovdata `publicData` (avd. II is unpublished there); Lovdata's compiled collection is §43-blocked. The clean route is the municipalities/counties themselves — each publishes its own forskrifter — i.e. fragmented, per-issuer fetchers.
- ~37k docs at full scope → a 2–4× corpus; would trigger a droplet resize (4–8 GB) and likely the embedding warm-transient / on-disk vector-store rework before ingesting.
- **Leverage:** medium, niche (municipal lawyers, planners — "95% of users don't need municipal regs").
- **Effort:** high — heavy multi-source engineering. **Parked 2026-07-18** as future work alongside D-DIRECT-1.

#### D-BLOCKED — legally inaccessible

Documented for clarity; do not attempt. See "Currently out of scope" for the legal reasoning.

- **Lovdata's full `domsregister`** (appellate + district + specialized, all-court collection).
- **Lovdata's editorial layer** on case law (headnotes, sammendrag, stikkord, classification, cross-references).
- **Pre-2004 Høyesterett full decisions** held only in Lovdata's collection.
- **Lovdata's commentary** (kommentarutgaver, Lovdata Pro features).
- **Lagmannsrett / tingrett decisions in bulk** — the systematic collection only exists at Lovdata; only sporadic individual cases reach `domstol.no`.

### Class E: Distribution

**E1. Local package distribution — SHIPPED, THEN WITHDRAWN; Docker image — deferred**
- `pip install lovspor` / `uvx lovspor` shipped through `0.3.0`, then the releases were removed from PyPI on 2026-07-14 after the commercial pivot. Resumed 2026-08-03 with `0.4.0` under the open-infrastructure ruling — versioned PyPI installs are the current consumer path again (`docs/releasing.md`).
- `docker run lovspor mcp ...` remains an option for private deployments and enterprise customers that require their own infrastructure.
- **Leverage:** low for the hosted default; potentially high for enterprise deployment.
- **Effort:** Docker image ~low.

**E2. Public docs site (mkdocs-material)**
- GitHub Pages.
- Showcase + remote-MCP connection tutorials + API/tool reference.
- **Effort:** low.

**E3. Hosted MCP endpoint — ACTIVE SPRINT 12; transport shipped 2026-07-16**
- Cloud-hosted server with auto-refreshing `lovverk`.
- Users configure a URL and authenticate instead of installing the engine or cloning the corpus.
- Commercial requirements: HTTPS MCP transport, credentials/OAuth, quotas, rate limits, usage metering, privacy controls, deployment, monitoring, and eventually billing. *(Historical framing — billing was dropped 2026-08-06, `decisions.md` §17; the operational items stand.)*
- **Progress:** live since 2026-07-18, now at `https://lovspor.no/mcp` — Streamable HTTP transport (`lovspor mcp-http`) with bearer-token auth, per-credential quotas and rate limiting, behind Caddy-terminated TLS (`deploy/digitalocean/`). Self-service OAuth shipped **and was enabled there** 2026-07-21, verified end to end from both Claude Code and the Claude Desktop connector. Usage metering and monitoring remain outstanding (billing is no longer planned — dropped 2026-08-06, `decisions.md` §17) — as does deliberate signup gating (registration state is an operator-side WorkOS tenant setting; it accepted sign-ups at the 2026-07-21 verification). *(**Update 2026-09-26 — owner decision, #343:** the hosted instance now runs opaque-token mode only; the AuthKit variables there are intentionally empty and hosted OAuth is not to be restored. The 2026-07-21 enablement above is kept as history; the feature stays supported for self-hosted instances.)* *(**Update 2026-09-30 — owner decision, supersedes #343:** hosted OAuth is enabled again on the hosted instance, alongside opaque tokens. Verified live that day: RFC 9728 discovery answers 200, and a Claude.ai connector (Dynamic Client Registration) and a ChatGPT developer-mode connector both logged in over OAuth and called tools. Signup gating and metering remain outstanding as above.)*
- **Effort:** high (auth, hosting, SLA).
- **Risk:** the project becomes a SaaS, which is a different problem domain. This risk is now accepted deliberately and managed through a bounded beta before billing work.

### Class F: Trust and provenance

**F1. Per-section Lovdata deep links**
- Frontmatter on each section gains a `lovdata_url` anchored to the `§` on lovdata.no.
- AI consumers can cite back to Lovdata directly.
- **Leverage:** medium. User trust, verifiability.
- **Effort:** low.

**F2. Cryptographic manifest signing**
- GPG-sign the manifest on each sync; consumers verify on read.
- **Leverage:** low today, useful once `lovverk` is a downstream trust anchor.
- **Effort:** low.

### Class G: Long-game

**G1. Multi-jurisdiction**
- Same engine, different sources: Riksdagen (SE), retsinformation.dk (DK), Althingi (IS).
- Or: add a Polish module to compete head-on with polish-law-mcp.
- **Leverage:** very high (brand expansion).
- **Effort:** one sprint per jurisdiction.
- **Risk:** focus dilution.

**G2. Web UI for browsing `lovverk`**
- Static site (mkdocs or Next.js).
- For humans not using AI.
- **Leverage:** low. The audience is AI agents, not humans reading Markdown.
- **Effort:** medium.

---

## Recommendation

> **What actually sets priorities today (2026-08-25).** Neither ordering below. Current work is
> the observatory line and its open issues — **#167** (observation SLA and scheduling),
> **#166** (source-domain migration), **#151** (discovery beyond sitemaps) — plus the frozen
> LLHB benchmark's two remaining steps, **#168** (the layer-3 post-hoc artifact that ruling
> #30(a) requires) and **#169** (the Fable confirmatory ceremony). The backlog below is
> preserved because its arguments still hold; it is not a queue anyone is working from.

> **Status change 2026-07-14** *(historical — the commercial framing was superseded 2026-07-30 by the open-infrastructure direction; see the note at the top)*: Hosted MCP (E3) supersedes the ordering below as the active commercial priority. The earlier recommendations are retained as the option backlog and should be reconsidered after the hosted beta identifies concrete retrieval, coverage, or adoption gaps. Current priorities are set by `docs/publication-plan.md`, not by this section.

### Active commercial priority (historical — superseded 2026-07-30)

1. **Hosted Lovspor MCP foundation** (E3 / Sprint 12): remote transport, hosted corpus runtime, access control, quotas, privacy, and operational hardening.
2. **Grounded research workflow:** evaluate a high-level evidence-bundle tool while preserving the existing 16 composable tools.
3. **Per-section Lovdata deep links** (F1): make every answer easier to verify against the source provider.
4. **Client onboarding and eval evidence** (E2): tested connection paths, scenario demos, and measured citation/quote/tool-selection quality.

### Preserved option backlog

Top three by **value × novelty** (unchanged by the Sprint 11 hardening wave, which paid down review debt rather than opening new capability — Class B remains complete, and no new option displaced these):

1. **AST + cross-reference graph** (Classes A1, A2). With Class B now complete (`diff_law_versions` shipped), this is the next value×novelty target. A larger investment, but unblocks many later sprints. The AST enables: better `get_section`, structural diffs (complementing B2's textual diff), navigation tools, and a richer `cross_references` field on `get_section` (currently regex-based, B-tier scope).
2. **Høyesterett via `domstol.no`** (Class D-DIRECT-1). The realistic version of the old Class D2 "Domsregister" entry — Lovdata's full case-law collection is legally blocked (§43; see "Currently out of scope"), but apex precedent via the courts' own publication is sprint-sized and legally clean. Closes the largest qualitative gap reachable without legislative change. Genuinely novel — no Norwegian-law MCP has case law.
3. **Per-section Lovdata deep links** (Class F1). Low effort, medium leverage: each section's frontmatter gains a `lovdata_url` anchored to the `§`, so AI consumers can cite straight back to Lovdata for verification.

Top three by **adoption × reach**:

4. **Docker image** (remaining half of Class E1; local PyPI distribution shipped through 0.3.0, was withdrawn, and resumed 2026-08-03 with 0.4.0). A `docker run lovspor mcp` path for private or enterprise deployments.
5. **Public docs site + showcase** (Class E2). Discoverability.
6. **`lovtidend-avd1`** (Class D-API-3) — the one remaining pure-pipeline `publicData` add (change-announcement overlay). NB (2026-07-18): the previously-listed `historiske-lover` + `gjeldende-lokale-forskrifter` are **not** in the live catalogue — local regs moved to D-DIRECT-6 (municipal sourcing, not pipeline), `historiske-lover` unconfirmed.

---

## Currently out of scope

**Promoted out of this section:** Hosted MCP endpoint (E3) was previously deferred because it moves the project into SaaS territory. That consequence is now accepted; E3 is the active Sprint 12 priority described above.

**Strategic deferrals:**
- **Multi-jurisdiction** (G1) — premature; would dilute focus.
- **Web UI** (G2) — the audience is AI agents, not humans.

**Legally inaccessible** (see Class D-BLOCKED above):

The judgments themselves are public domain under *åndsverkloven* §14, but Lovdata's *database* of them is protected under §43 (Norway's implementation of EU Database Directive 96/9/EC), and Lovdata's editorial enrichment (headnotes, sammendrag, classification, cross-references) is original creative work and copyright-protected.

The position was tested and settled in *Lovdata vs Liland & Edvardsen* (Høyesterett 2019, the "Rettspraksis.no" case): scraping individual judgments from Lovdata's collection violates §43 even though the underlying judgments are public domain. Substantial extraction = §43 violation. Settled Norwegian law.

Lovdata is the institutional consolidator since 1981; courts pipe decisions into them; the editorial layer compounded over ~45 years. The legal paths around this are: (a) `domstol.no` for courts that publish directly — Høyesterett does (Class D-DIRECT-1), most lower courts don't; (b) court-by-court archive harvesting from primary sources, gargantuan and mostly paper; (c) wait for legislation to extend NLOD coverage to case law (ongoing political pressure, no commitment, no timeline).

Until (c), the following remain out of scope as a matter of Norwegian law, not project preference:

- Lovdata's full `domsregister` (appellate + district + specialized).
- Lovdata's editorial layer on any case law.
- Pre-2004 Høyesterett full decisions held only in Lovdata's collection.
- Lovdata's commentary (kommentarutgaver, Lovdata Pro).

---

*Last reviewed: 2026-08-25 — observatory (ADR-0010) added as its own track: it was the entire
active line of work and this document did not mention it. Engine test count and corpus document
count replaced with dated snapshots plus their live sources, after both had drifted (1161 tests
against 3,107 test functions; ~5,911 documents against 5,878). Known gaps gained the three open
observatory issues. The Recommendation section now says plainly that neither of its orderings is
what sets priorities. Previous review: 2026-08-02 — the 2026-07-14 commercial framing marked historical after the 2026-07-30 open-infrastructure supersession (`decisions.md` §1); hosted-endpoint auth facts aligned with production. Previous review 2026-07-16 (Sprint 12 item 1 — Streamable HTTP transport shipped). Written 2026-07-14 for the commercial pivot to Hosted Lovspor MCP; PyPI withdrawal; E3 promoted to active Sprint 12 without removing the prior option catalogue. The post-Sprint-11 engine/corpus inventory and the 2026-05-18 source-legality structure remain in force. Roadmap is intended for quarterly review. Items move between classes through discussion in the issue tracker.*
