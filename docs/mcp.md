# MCP server — lovverk for AI assistants

`lovspor mcp` is a stdio MCP (Model Context Protocol) server that exposes the [`lovverk`](https://github.com/bartoszkobylinski/lovverk) Norwegian-law corpus to AI assistants — Claude Desktop, Claude Code, or any other client that speaks MCP. The assistant gets twenty-one read-only tools and uses them to answer real legal-research questions from the live corpus instead of stale training data.

> **Distribution (updated 2026-08-03).** The engine is AGPL-3.0-licensed open infrastructure, public on GitHub, and **Lovspor is distributed on PyPI** as [`lovspor`](https://pypi.org/project/lovspor/) — publishing resumed at `0.4.0`, the earlier `0.2.0`–`0.3.0` releases having been withdrawn during a July 2026 pivot. The commands below use the on-demand `uvx lovspor …` form, which resolves the latest release from PyPI — versioned and immutable, and `uvx lovspor@0.4.0 …` pins one; to run unreleased changes, use `uv run --project /path/to/lovspor lovspor …` from a checkout instead — see [§ Running from a local checkout](#running-from-a-local-checkout). Local stdio is a first-class, fully supported path either way. A hosted MCP endpoint (live since 2026-07-18) is an optional operated access layer — see [§ Streamable HTTP transport](#streamable-http-transport).

Sprint 9 added a four-layer grounding-and-verification path for AI consumers: `semantic_search` finds candidates by meaning, `get_section` returns verbatim text plus validated `cross_references`, `verify_quote` confirms a verbatim quote actually appears in the cited section, and `validate_citation` is the off-ramp for ambiguous citations.

This document covers the full setup: prerequisites, configuration for two common clients, every tool with sample input and output, the typical discovery flow, troubleshooting, limitations, and legal attribution.

---

## At a glance

- **Transport:** stdio by default (`lovspor mcp`) — each user runs their own copy locally; no inbound network surface, no shared infrastructure, no auth needed. The sole outbound call is [`semantic_search`](#semantic_searchquery-dataset-limit-min_score) embedding your query via OpenAI — see its **Privacy** note. A Streamable HTTP transport (`lovspor mcp-http`) serves the hosted instance, live since 2026-07-18 — see [§ Streamable HTTP transport](#streamable-http-transport).
- **Data path:** the server reads a local clone of the `lovverk` Markdown corpus. The lovspor scheduled workflow keeps `lovverk` current; the user re-runs `lovspor fetch-corpus` (which fast-forwards the cache) to pick up updates.
- **Tools:** twenty-one read-only, manifest-and-filesystem-only (one of them, `semantic_search`, additionally calls the OpenAI embeddings API at query time — see the tool's section below). Three of the twenty-one (`get_law_at`, `list_law_versions`, `diff_law_versions`) are time-machine tools that read past versions of acts directly from the corpus's git history. They answer corpus history — what the corpus contained at the end of a UTC date — never which provisions were legally in force on that date (ADR-0002; see the temporal contract under `get_law_at`).
- **Engine sync:** untouched. MCP is a *consumer* of `lovverk`; the producer is the `.github/workflows/sync.yml` cron in `lovspor`. They're decoupled by design ([`docs/decisions.md` §1](decisions.md)).

---

## Streamable HTTP transport

`lovspor mcp-http` serves the same twenty-one read-only tools to remote clients over the MCP Streamable HTTP transport. It is what the hosted instance runs:

> ✅ **Live since 2026-07-18; the endpoint is `https://lovspor.no/mcp`** — the only name the hosted instance answers to since the personal-domain alias was retired on 2026-09-17. TLS is terminated by Caddy (automatic Let's Encrypt) on a dedicated DigitalOcean droplet provisioned from `deploy/digitalocean/`. **Every request requires authentication** — anonymous and invalid-token calls return 401. The hosted instance accepts **both credential modes** ([§ Authentication](#authentication-two-modes)): operator-issued opaque `lsp_…` bearer tokens (`lovspor tokens issue`), with per-credential quotas and rate limiting, **and hosted OAuth** through WorkOS AuthKit, so chat-app connectors (Claude.ai, ChatGPT) can log in without a pasted token *(owner decision 2026-09-30, which supersedes the 2026-09-26 opaque-token-only decision of #343; that decision in turn superseded the 2026-08-02 statement that both modes were active)*. Observed 2026-09-30: `GET https://lovspor.no/.well-known/oauth-protected-resource/mcp` returned 200 with `resource` = `https://lovspor.no/mcp`, the AuthKit domain as the sole authorization server and `bearer_methods_supported` = `["header"]`; a Claude.ai custom connector (OAuth, "Register automatically") connected and called `search_laws`; a ChatGPT developer-mode connector (OAuth) connected and returned arbeidsmiljøloven § 1-1. The AuthKit environment is WorkOS **Staging** at the time of writing, so its domain is deliberately not written here — read it from the discovery document.
>
> ⚠️ **The app itself still speaks plaintext HTTP and binds `127.0.0.1` by design** — lovspor never terminates TLS, a proxy in front of it does. If you run `mcp-http` yourself, keep it on localhost behind a TLS-terminating proxy (see `deploy/digitalocean/README.md`): a bearer token on an exposed port travels in the clear and can be read and replayed.

```bash
uvx lovspor mcp-http --host 127.0.0.1 --port 8000
```

Defaults are `--host 127.0.0.1 --port 8000`; `--corpus-path` behaves exactly as it does for `lovspor mcp`. The MCP endpoint is served at `/mcp`.

### Authentication: two modes

lovspor is always an OAuth **resource server** — it verifies tokens, it never issues them. Which kind of token it accepts depends on whether the AuthKit pair is configured:

| | **Opaque tokens** (default) | **Hosted OAuth** (`--authkit-domain` + `--public-url`) |
|---|---|---|
| Configure | nothing — this is the default | both flags, or both env vars |
| Who it serves | developer clients that have a paste-a-token field (Claude Code, Cursor) | chat-app connectors that require OAuth 2.1 and have no such field (ChatGPT, Claude.ai) — **plus** everything the default mode serves |
| Credential | `lovspor tokens issue --label ...` → an `lsp_…` token | the user logs in through WorkOS; no manual step |
| Discovery | none — no `.well-known`, no `/authorize`, no `/token` | `GET /.well-known/oauth-protected-resource/mcp` advertises WorkOS as the authorization server (RFC 9728) |
| Quota bucket | per-credential `Limits` from the store | own counters per user, keyed `workos:<sub>`, against the shared self-service defaults |
| Instance ceiling | none — the operator bounds the aggregate by choosing how many tokens to issue | a server-wide in-flight and daily cap, because sign-up makes the identity count no longer the operator's to control |

### Limits

Two layers, both enforced on every tool call.

**Per caller.** Hand-issued credentials carry their own `Limits` in the store, editable per credential with no deploy. Self-service users get their own counters against one shared set of defaults — deliberately tighter than the hand-issued ones, because an anonymous sign-up and a named tester are different risk:

| | in flight | per minute | burst | per day | semantic searches/day |
|---|---|---|---|---|---|
| Hand-issued default | 4 | 120 | 30 | 5 000 | 500 |
| Self-service default | 2 | 60 | 20 | 1 000 | 100 |

The in-flight number is the one that matters. Tool bodies run on `asyncio.to_thread`, whose pool is `min(32, cpu_count + 4)` — **five** threads on the production droplet — so a self-service caller allowed four of them could stall every other client without exceeding any documented limit.

**Per instance** (hosted-OAuth mode only): **4** calls in flight, **20 000** calls per day, and **8 000 semantic searches** per day across all users. Every per-caller brake multiplies by the number of identities, and with self-service sign-up nobody bounds that number; the ceiling is what the box and the embedding budget are actually protected by — `semantic_search` embeds each query through the operator's OpenAI key, so the bill scales with total calls, not per-user calls.

All of it is overridable from the environment, so retuning a live service is an edit and a restart rather than a release:

```
LOVSPOR_SELF_SERVICE_MAX_IN_FLIGHT     LOVSPOR_SERVICE_MAX_IN_FLIGHT
LOVSPOR_SELF_SERVICE_RATE_PER_MINUTE   LOVSPOR_SERVICE_DAILY_QUOTA
LOVSPOR_SELF_SERVICE_RATE_BURST        LOVSPOR_SERVICE_PAID_DAILY_QUOTA
LOVSPOR_SELF_SERVICE_DAILY_QUOTA       LOVSPOR_SEMANTIC_QUERY_MAX_TOKENS
LOVSPOR_SELF_SERVICE_PAID_DAILY_QUOTA  LOVSPOR_SEMANTIC_QUERY_CACHE_ENTRIES
LOVSPOR_HISTORICAL_CACHE_MIB
```

An unset or empty variable keeps the default; anything that is not a positive integer is a startup refusal, so a typo in a deployment env file cannot silently serve the built-in value instead of the one the operator meant. Counters are per process and in memory: a restart forgives the day, and the numbers are placeholders until real self-service traffic replaces the guesswork.

### What the hosted endpoint costs to run

Twenty of the twenty-one tools read files and git: they cost the operator nothing per call. `semantic_search` is the exception — it embeds the caller's query through the operator's OpenAI key. The *corpus* vectors are not part of that: they are computed once during sync and shipped as int8 sidecars inside `lovverk`, so a search re-reads them from disk and pays only for the question.

Two mechanisms bound that payment, and they answer different halves of it.

**A query is not a document.** `OpenAIEmbedder` truncates at the model's own 8 191-token ceiling, which is right for a section of law and three orders of magnitude more than a question needs. `semantic_search` caps the *query* at **256 tokens** before embedding, and says so in `notice` when it bites. That cap is what fixes the unit price: counting calls cannot, because the price of a call is set by its length.

**The same questions repeat.** Query vectors are cached in-process (1 024 entries, LRU, keyed on the NFKC-folded query), so the second and later askings of a common question cost nothing at all.

At `text-embedding-3-large` rates of **$0.13 / 1M tokens**:

| | worst case | typical (a ~20-token question) |
|---|---|---|
| One semantic search | $0.000033 | $0.0000026 |
| One self-service user, full daily budget | $0.0033/day | $0.0003/day |
| **The whole instance, ceiling saturated** | **$0.27/day ≈ $8/month** | pennies |

The last row is a hard bound, not a projection: it holds regardless of how many people sign up, because the instance ceiling is not per user. At the default budgets it accommodates 80 users a day each spending their full personal allowance.

For comparison, the same endpoint without these bounds — an 8 000-token query, 5 000 calls a day, no instance ceiling — costs **$5.20 per user per day**, and ten motivated users would be $1 560 a month.

Enabling hosted OAuth:

```bash
lovspor mcp-http \
  --authkit-domain https://your-project.authkit.app \
  --public-url https://lovspor.example.com/mcp
# or, equivalently, as env vars (what the systemd unit uses):
#   LOVSPOR_AUTHKIT_DOMAIN=https://your-project.authkit.app
#   LOVSPOR_PUBLIC_URL=https://lovspor.example.com/mcp
```

`--public-url` is **lovspor's own public `/mcp` URL**, not WorkOS's — it is the RFC 8707 resource identifier the access token is bound to, so a token minted for a different resource cannot open this server. It must match the URL clients actually connect to, including scheme and path.

> ⚠️ **The two are all-or-nothing: giving one a value without the other refuses to start** (`ConfigError`, before the port is bound). Half a config would otherwise boot straight past the auth boundary — discovery off, WorkOS JWTs never verified — so a typo'd deploy unit would look healthy while every self-service connector failed to log in. A service that won't start is the loud failure; that one is the quiet one.
>
> "Set" means *has a non-empty value*. `LOVSPOR_AUTHKIT_DOMAIN=` (present but empty) counts as unset and selects opaque-token mode, matching how the CLI treats an empty env var — so exporting an empty placeholder for one of them is safe, but it also won't warn you that OAuth is off.

Both token types are accepted at once in hosted mode: a bearer with two dots is verified as a WorkOS RS256 JWT (signature against the AuthKit JWKS, issuer, audience, expiry), anything else falls through to the credential store. Issued `lsp_…` tokens keep working unchanged when you turn OAuth on.

**What the WorkOS side must have** (learned bringing the hosted instance back to OAuth on 2026-09-30):

- **Dynamic Client Registration enabled.** Chat-app connectors register themselves as OAuth clients; without DCR they have no client to log in with.
- **The MCP resource defined and set as the default**, with exactly the value of `--public-url` (for the hosted instance, `https://lovspor.no/mcp`). lovspor refuses any JWT whose audience is not `LOVSPOR_PUBLIC_URL` (`src/lovspor/workos_auth.py`), so a token minted for another resource fails even though the login itself succeeded. On 2026-09-30 a stale default resource — the retired personal domain — made Claude.ai fail with "Authorization failed".
- **CIMD only if you want it.** Claude.ai's default registration choice, "Use Claude's published identity" (Client ID Metadata Document), fails unless CIMD is enabled in WorkOS. With DCR alone, pick "Register automatically" in the connector dialog.

**Connecting a chat app** (both verified against the hosted instance on 2026-09-30):

- **Claude.ai** — add a custom connector with the URL `https://lovspor.no/mcp`, choose **Sign in now**, and under client registration choose **Register automatically**. Log in through the AuthKit page it opens.
- **ChatGPT** — turn on **developer mode**, create a connector with the same URL and **OAuth** as the authentication, and log in through the AuthKit page.

**Connecting Claude Code** (verified against the hosted instance on 2026-10-30, #729): `claude mcp add --transport http lovverk https://lovspor.no/mcp` registers the server; `claude mcp get` then reports `Needs authentication`. In a session, `/mcp`, the server, then **Authenticate** opens the browser and prints the same link with a `URL >` prompt for a callback address. AuthKit offers email or Google, then a consent page warns that the `localhost` redirect is an unverified application, which is expected here, because that application is Claude Code on the user's own machine. The browser then shows "Authentication successful", and `/mcp` lists the server with 18 tools. The walk ran on the name `lovverk-hosted`, which was added before the session started; the command above was run separately in an empty project with the `lovverk` stdio server already registered at user scope, where it added a local entry that reached `Needs authentication`. A sign-in started from the `authenticate` tool inside a session instead, and opened about two minutes later, ended in `ERR_CONNECTION_REFUSED` with no flow left to complete, while a new link opened at once worked. Why that flow ended is not established, and `/mcp` did not show it.

**Connecting VS Code** (verified against the hosted instance on 2026-10-30, #729; the installed app reads 1.144.0): **MCP: Add Server**, **HTTP**, the address and the server ID `lovverk` write a `type: http` entry to the user `mcp.json`. VS Code asks to authenticate to the AuthKit domain and to open the external site. AuthKit's consent page names "Visual Studio Code", lists email, profile and ongoing access (the client asks for `email offline_access openid profile`), and carries the same unverified-application warning, here for a `127.0.0.1` redirect. After sign-in the server log recorded `ListToolsRequest` and the VS Code log `Discovered 18 tools`. **The first chat question did not reach lovverk:** at 22:10:08 UTC `POST /mcp` answered 401, the chat showed "The MCP server lovverk requires authentication", answered with correct-looking text anyway, and the server logged no `CallToolRequest`. After signing in again, with a fresh chat in Agent mode and the tool allowed, `CallToolRequest` arrived at 22:14:18 and 22:14:50 UTC and the answer quoted "§ 8-18. Sykepenger fra arbeidsgiveren". Why the 401 followed a successful sign-in is not established. The status bar still showed Copilot's **Sign In** throughout, so no statement about Copilot plans follows from this walk.

Client UIs change; if a label above has moved, the three things that matter are the URL, OAuth as the authentication method, and registration by DCR.

**How it differs from stdio** — both differences exist because an HTTP server shares one process across many clients, while stdio serves exactly one:

- **Tool bodies run on worker threads.** The MCP SDK calls a synchronous tool handler inline on its single event-loop thread, so one slow call (a `search_body` scan, a `semantic_search` embedding round-trip, a `git` subprocess for the time-machine tools) would stall *every* other client. Over HTTP each tool body is offloaded to a thread, so calls make progress concurrently.
- **Indices are warmed at startup.** The corpus indices (~270 MB body index measured 2026-07-29 on 5,913 docs, ~200 MB embeddings when an OpenAI key is configured) are built before the server accepts traffic, so no request pays a multi-second cold build while holding the reader's cache lock. The cost is a slower start and a higher memory floor. stdio deliberately stays lazy: a client that only queries metadata should never pay for an index it may not touch.

Two probes are exposed for operators, both unauthenticated and deliberately cheap (readiness stats `manifest.json` rather than parsing it or shelling out to git, so a probe loop cannot stall the server):

| Endpoint | Meaning |
|---|---|
| `GET /healthz` | process is up — `{"status": "ok"}` |
| `GET /readyz` | corpus is present — `{"status": "ready", ...}`, or `503` `{"status": "unavailable", ...}` |

`/readyz` also carries a **runtime attestation**: what this process actually runs, computed once at startup and served beside `status` on both the `200` and the `503` answer (only `ready` moves between them), so the release probe can capture it verbatim as the `process` observation of `deployment-capabilities.json` (ADR-0014 Decision 4). It attests the process, never a file: the tree hash covers the package the interpreter imports and the environment hash covers the distributions it imports — a `git pull` without a successful `uv sync` shows up as a mismatch rather than being papered over by a lockfile. The route is unauthenticated, so the payload is public by construction — no secret, URL, hostname, commit or timestamp is in it.

- `schema_version` — `"1"`; a further field is a schema bump.
- `ready` — `true` on `200`, `false` on `503`; the same corpus-present rule `status` follows.
- `runtime_identity.tree_sha256` — SHA-256 over the installed `lovspor` package files, excluding `lovspor/site/`, `__pycache__/` and `*.pyc`.
- `runtime_identity.environment_sha256` — SHA-256 over the installed distributions in `lovspor`'s production dependency closure (normalised name, version, direct URL where one applies), enumerated through `importlib.metadata`; never derived from `uv.lock`.
- `runtime_identity.interpreter` — implementation and `major.minor.patch`, e.g. `cpython 3.12.11`.
- `tool_surface_sha256`, `tool_count` — the tool-surface descriptor (every tool's name, description, input and output schema, in one canonical JSON form) of this very server instance, so what a client's `tools/list` returns can be compared with what the process claims to serve.
- `credential_modes` — `["token"]` or `["token", "oauth"]`; `oauth_configured` — whether the AuthKit pair was set when the process started. Both are the process's own claim about its configuration, not an observation of the public path.

The site build computes the expected values with the same functions from the checkout it builds from and reports each comparison (`runtime_tree_match`, `environment_match`, `tool_surface_match`) as an observed fact, never as "up now". Richer freshness (corpus age, staleness, HEAD commit) stays behind the [`corpus_status`](#corpus_status) tool rather than the probes.

### Release probe and drift check

`deployment-capabilities.json` — the one artifact a hosted claim on the site may trace to (ADR-0014 Decision 4) — is written at release time by **`lovspor release-probe`** and re-checked hourly by **`lovspor site-drift-check`**. Both run the same probe (`lovspor.site.probe`) and share one `state` derivation with the build (`lovspor.site.capabilities.derive_state`); a document whose `state` is not that function of its own `observation` is invalid everywhere.

**What is observed.** Two subjects, each on its own:

| Subject | How | Recorded |
|---|---|---|
| `process` | `GET http://127.0.0.1:8000/readyz` over loopback | `ready` and the attestation above, verbatim, on both `200` and `503`. A payload outside the attestation schema is `unobserved, schema_invalid`; no answer is `network` / `timeout`; any other status `http_<code>`. |
| `transport` (a) | an unauthenticated `POST https://lovspor.no/mcp` (an `initialize`, as any client's first message), through Caddy | `status_code` and the `WWW-Authenticate` challenge, verbatim. The documented answer is `401` with a `Bearer` challenge; `421`, `404`, a `5xx` or a `200` is recorded as it came and is a failed step. No answer leaves the whole transport `unobserved`. |
| `transport` (b) | only after (a) answered the Bearer `401`: MCP `initialize` → `notifications/initialized` → `tools/list` over Streamable HTTP with the probe credential | `outcome` (`ok`, `http_<code>`, `protocol_error`), `served_tool_surface_sha256` and `served_tool_count` — the listed tools hashed by the descriptor's own function, so the served surface and the process's attested surface compare one canonical form with itself. |
| `oauth_discovery` | `GET https://lovspor.no/.well-known/oauth-protected-resource/mcp` | `absent` on `404`; otherwise validated **semantically**, never for presence: `resource` must equal `https://lovspor.no/mcp` exactly (scheme, host, path — the constant the probe itself targets), `authorization_servers` must be non-empty, and each entry's RFC 8414 metadata (`/.well-known/oauth-authorization-server`, then `/.well-known/openid-configuration`) must be fetchable with an `issuer` naming the entry. Verdict `valid` or `invalid` with one reason — `resource_mismatch`, `no_authorization_server`, `issuer_unreachable`, `issuer_mismatch`, `malformed` — beside the document's SHA-256. The OAuth flow itself is not exercised. |

`observed_at` is the probe's clock, read once per run in RFC 3339 UTC; `observer` is `release-probe` or `drift-timer`. `hosted_state` is derived, not stored: `available` only when a real client call listed the served tools through the public path and found the surface the process attests — loopback readiness alone can never yield it.

**The observer-failure rule.** A failure attributable to the probe — its credential, its network, its tooling — is recorded as `unobserved` with its reason; only a failure attributable to the host is an observed failure. So a `401`/`403` on step (b) right after (a) observed the auth layer answering the expected Bearer `401` is `unobserved, probe_credential_rejected` — the auth layer refused *our* token, which says nothing about whether valid clients are served — and a credential that cannot be loaded is `unobserved, probe_credential_missing`. Either leaves `transport_surface_match` and `hosted_state` `unknown`, never `unavailable`; the site then says "not attested (unobserved: reason)" rather than "down". **Hosted state never gates the release**: the document is written in every state.

**The warm window (#584).** `systemctl restart lovspor-mcp` leaves the process unbound for about thirty seconds while it warms its indices: loopback refuses and Caddy answers `502`. A release built then once published `hosted_state: unavailable` until the next release. The probe still observes one instant and never retries; `lovspor release build` decides which instant to record (`lovspor.release.warm`): while an observation says nothing answered — `process` `unobserved` with `network`/`timeout`, `transport` `unobserved`, or step (a) answered `502`/`503`/`504` — it observes again every 5 s for at most 90 s (one stderr line per retry, `release probe: hosted MCP not answering (warm window?); observing again in 5 s`) and records the last observation whatever it says. An answer of the subject's own — a `503` from `/readyz`, any other status on `/mcp` — is recorded at once. `lovspor release-probe` and the drift check are unchanged: each observes once.

**The probe credential.** A dedicated opaque token, issued like any other and constrained by quota and lifetime (scope enforcement does not exist yet — its authority equals any token's read-tool authority):

```bash
lovspor tokens issue --label site-probe --expires-in-days 30
```

Then set tiny `Limits` on that record in the credential store (`~/.config/lovspor/credentials.json` of the `lovspor` user on the droplet; the server re-reads the file on change): `max_in_flight` `1`, `rate_per_minute` `6`, `rate_burst` `3`, `daily_quota` `100`, `paid_daily_quota` `1` (the schema minimum — the probe never calls `semantic_search`). The hand-issued defaults in `Limits` are the beta brake, not the probe's.

Store the plaintext **root-owned, mode `0600`**, outside the repository and the release tree:

```bash
install -d -m 700 /etc/lovspor/credentials
umask 077 && printf '%s\n' 'lsp_…' > /etc/lovspor/credentials/site-probe
```

Both units receive it through systemd `LoadCredential=site-probe:/etc/lovspor/credentials/site-probe`, which hands the process a copy at `$CREDENTIALS_DIRECTORY/site-probe`; the commands read that path by default (`--probe-token-file` / `LOVSPOR_PROBE_TOKEN_FILE` override it for a manual run; `-` reads stdin). `lovspor-publish.service` builds as the build user, which cannot read that root-only copy, so `publish-release.sh` passes it on stdin as `--probe-token-file -` — the open fd is read, never re-opened by path as `/dev/stdin` would be (issue #467). The units run as `root`, like `lovspor-publish.service`; the secret is never readable by `User=lovspor`, the MCP service's identity, never in an environment file, and never written into any document or log — only outcomes are recorded.

**Rotation.** Before the 30-day expiry (the drift timer names `probe_credential_rejected` the hour after it lapses): issue a new token with the same label, write the file, revoke the old id with `lovspor tokens revoke`, then release again so the served document is one the new credential produced.

**The drift timer.** `lovspor-site-drift.timer` runs `lovspor-site-drift.service` hourly (`Persistent=true`, off the fetch timer's minute) and yields to a release, never stopping one (#545): a check fired while `lovspor-publish.service` runs waits behind it (`After=`), and its `ExecCondition=` skips a run that still finds the release busy, which leaves the unit `inactive`, not `failed`, so no alert fires. Its **first action** is the admin socket's four facts (ADR-0014 Decision 4, Decision 6): the socket exists with mode `0660` and the release group, the release/reconcile identity can `GET /config/` over it, `lovspor` cannot — attempted as that user, never derived from the bits — and nothing listens on TCP `localhost:2019`. A Caddy restart is what takes those away, so the hourly timer is what catches a permission regression within the hour; any of the four failing exits `4` naming the socket precondition, before any probe runs and never reported as drift. The same four assertions are what the first-migration rehearsal makes after each of its two restarts. Then the check fetches the served `https://lovspor.no/deployment-capabilities.json`, runs the probe as `observer: drift-timer`, derives `state` against the served document's **own** `checkout` — a moved work tree without a release is not drift of the hosted state; a restart that changed what the process runs or serves is — and compares the two `state` parts only, never `observed_at`, `observer` or an unobserved `reason`. A rotated-but-unreleased or expired probe credential is drift of the same kind (`transport.authenticated.status` moves) and fails the unit within the hour; the fix is rotation, then a release.

**Exit codes.** `release-probe`: `0` written (in every observed state), `1` refused (dirty or absent work tree, a target that is not an `http(s)` URL), `2` usage. `site-drift-check`: `0` no drift, one summary line; `1` drift — one line on stderr, `site-drift-check: drift … fields=<dotted paths>`, surfaced as a failed unit; `2` usage; `3` the served document could not be fetched or is invalid (`site-drift-check: served_document_unavailable reason=<network|timeout|http_<code>|invalid>`), its own failure, never reported as drift; `4` one of the admin socket's four facts does not hold (`site-drift-check: admin socket precondition unmet: …`), read before anything was observed. `systemctl --failed` and `journalctl -u lovspor-site-drift.service` show which.

---

## Prerequisites

1. **The `lovverk` corpus.** One command fetches it:

   ```bash
   uvx lovspor fetch-corpus
   ```

   This shallow-clones the corpus into `~/.cache/lovverk` (honouring
   `$XDG_CACHE_HOME`); a re-run asks whether anything new is published and
   fast-forwards the clone if so. `lovspor mcp`
   looks there by default, so you can omit `--corpus-path` entirely — the
   whole flow is `lovspor fetch-corpus` then `lovspor mcp`. Re-run
   `lovspor fetch-corpus` any time to refresh (the engine re-syncs daily at
   04:00 UTC).

   The shallow clone is enough for every current-law tool, but `get_law_at`
   and `diff_law_versions` then reach only as far back as the clone does. Add
   `--full-history` for the point-in-time tools — `uvx lovspor fetch-corpus
   --full-history` — which also deepens an existing shallow cache in place.

   **Or clone it yourself** to a custom path you then pass via `--corpus-path`:

   ```bash
   git clone https://github.com/bartoszkobylinski/lovverk.git ~/lovverk
   ```

2. **`uv` installed locally** — see [astral.sh/uv](https://docs.astral.sh/uv/). The MCP client invokes the server on demand via `uvx lovspor`, which resolves the `lovspor` package from PyPI — no clone needed. (Plain `pip install lovspor` works too; then the command is just `lovspor`.)

   Contributors, and anyone running unreleased changes, use a checkout instead — see [§ Running from a local checkout](#running-from-a-local-checkout) below.

3. **Optional: `OPENAI_API_KEY`** in the environment if you want the `semantic_search` tool. Missing key disables only that one tool — the other seventeen keep working without it. See [`semantic_search`](#semantic_searchquery-dataset-limit-min_score) below for the trade-off and cost.

---

## Quickstart — Claude Desktop

Add the following to your Claude Desktop config (path varies by OS — see [Claude Desktop docs](https://modelcontextprotocol.io/quickstart/user) for the exact location):

```jsonc
{
  "mcpServers": {
    "lovverk": {
      "command": "uvx",
      "args": ["lovspor", "mcp"]
    }
  }
}
```

This uses the default `fetch-corpus` cache (`~/.cache/lovverk`). To point at a custom clone instead, add `"--corpus-path", "/absolute/path/to/lovverk"` to `args`. Restart Claude Desktop. The server appears in the MCP indicator at the bottom of a new conversation.

Try it: ask Claude *"Use the lovverk MCP tools to tell me when Skatteloven was last updated."*

## Quickstart — Claude Code

Same config shape, registered via the Claude Code CLI:

```bash
claude mcp add lovverk -- uvx lovspor mcp
```

(Add `--corpus-path <path>` after `mcp` only to override the default cache.) Or edit `~/.claude.json` directly with the JSON above. Then `claude` in a fresh session — `/mcp` lists the registered servers.

---

## Tools

All twenty-one are read-only. None mutate the corpus or trigger a sync. Twenty are pure local (manifest + filesystem + git on the local clone); `semantic_search` additionally calls the OpenAI embeddings API at query time to embed the user's query — see its section for details.

**Every tool is listed with a title and MCP tool annotations** (`tools/list`, `lovspor.mcp_annotations`), as the Connectors Directory requires: a human-readable `title` (also as `annotations.title`), `readOnlyHint: true`, `destructiveHint: false` and `idempotentHint: true` on all twenty-one, and `openWorldHint: false` on all but `semantic_search`, which carries `openWorldHint: true` because the query text goes to the OpenAI embeddings API. Annotations are hints a client reads; they change no argument and no answer. A tool registered without a title stops the server from being built.

**Unsupported calls are refused, never answered (issue #570).** Every listed input schema carries `"additionalProperties": false`, and the server validates each call against exactly that schema before the tool runs, whatever the client checked. A refusal is an `isError: true` result, `Error executing tool <name>: …` (an `UnsupportedToolCallError`), listing every problem at once:

- an unknown tool — names the tools served;
- an undeclared argument — names it and the tool's accepted arguments; if another tool takes it, names that tool, and for a time-axis name (`observed_at`, `recorded_at`, `valid_at`, `as_of`, `at`, `date`, …) names the tools serving that axis, or lists the served axes when none does. So `get_section(…, observed_at=…)` is refused with a pointer to `get_observation_history` instead of answering with today's text;
- a wrong type, a `null` where the schema does not allow one, or a missing required argument — names the argument, the expected type and what was sent.

Types are strict JSON types: `"5"` is not an integer, `1` is not a boolean, and the string `"null"` sent for an optional argument is refused rather than read as JSON `null`. The one coercion kept is JSON Schema's own: `5.0` is an integer. A refused call never reaches the tool body, nor the hosted quota and usage accounting wrapped around it — the same as a call pydantic refused before.

### The start of an act: `act_commencement`

The corpus also holds acts that have been passed and have not started. The source says in
the header of an act when it starts ("I kraft fra"), in words: a date, several dates,
`Kongen bestemmer`, a budget year. The manifest keeps the words (`commencement_source`,
see [`data-model.md`](data-model.md)). The server reads them and holds them against
today's date on the Norwegian calendar.

`get_section`, `verify_quote` and `validate_citation` carry the result as one object. From
`get_section("forvaltningsloven", "1")` on 2026-12-24:

```json
{
  "act_commencement": {
    "about": {
      "subject": "act_as_a_whole",
      "does_not_determine": [
        "provision_commencement",
        "legal_validity",
        "provision_in_corpus",
        "citation_validity",
        "applicability"
      ]
    },
    "source_text": "Kongen bestemmer",
    "commencement_status": "not_in_effect",
    "status_reason": ["left_open_by_source"],
    "dates": [],
    "evaluation_date": "2026-12-24"
  }
}
```

**What it is about.** For an act, `commencement_status` and `status_reason` answer whether
the start that the source states has been reached on the evaluation day, and nothing else
(ADR-0012 point 4). `about` says so in fixed words that a program can compare, and it is the
same in every answer. Its `subject` is the act as a whole. `does_not_determine` lists the
questions that lie close to the start of an act and that `act_commencement` does not answer.
It limits this object, and not the answer around it:

| Question | What answers it |
|---|---|
| Has the act as a whole started? | `commencement_status`, for the day in `evaluation_date`. In a hit it is the day of the answer |
| Has one provision started? (`provision_commencement`) | The notes of the source, where it has one about the provision. They stand in the text. What a **law** changes and is not in force stands also, with few exceptions, in the `temporal_notice` of `get_section` and at the end of `get_law`, and `get_temporal_events` with `valid_at` gives each event that it reads a `commencement_status` of its own. For what a **regulation** changes, `temporal_notice` is nearly always `null`; see `get_section` below. `validate_citation` and `verify_quote` repeat none of it |
| Is the act, or a provision in it, valid law? (`legal_validity`) | No tool determines it |
| Is a provision in the corpus? (`provision_in_corpus`) | `list_sections` names each `§` that the server finds in the act, and `get_section` serves its text |
| Is a citation right? (`citation_validity`) | `valid` of `validate_citation`: it leads to one act and, if it names a `§`, to one `§` in it. What nothing looked up is in `not_checked` |
| Does the act apply to a case? (`applicability`) | No tool determines it |

So `valid: true` beside `in_effect` says two things: the corpus has the `§` that the citation
names, and the act that holds it has started. The provision can start later than its act, and
it can be repealed while the act stays. § 13 b of `trygderettsloven` starts on 2027-01-01 in an
act that started in 1967. On 2026-12-28 its citation is valid and the act is `in_effect`; ask
`get_section` to learn that the provision has not started. `valid: false` does not say that the
corpus lacks the provision. A citation is refused too when it names two of them, or a number
that the act has twice (`betalingssystemloven § 6-2`); `reason` says why. The list can get more
words later: look up the one you need and ignore the others.

| `commencement_status` | The start that the source states |
|---|---|
| `in_effect` | every date has been reached |
| `partly_in_effect` | a part has been reached and a part has not |
| `not_in_effect` | no part has been reached |
| `indeterminate` | the words support no answer |

`status_reason` is `null` for `in_effect`. Otherwise it is a list of one reason, or of the
first two together:

| Reason | The source |
|---|---|
| `date_ahead` | states a date that has not come |
| `left_open_by_source` | leaves the start or a part of it open: `Kongen bestemmer`, `Ikkje i kraft` |
| `stated_in_words` | states the start in other words: `Budsjettåret 2026` |
| `stated_period_ended` | states a period, and its last day has passed |
| `not_recorded` | states no start (`source_text` is then `""`) |

- `source_text` is what the source says, word for word. A few times it names a provision that
  started on another day (`2001-03-01, 2001-07-01 (§ 8-1)`); such words are not evaluated.
- `dates` are the start dates in it, in the order of the source. A period gives its first
  day. The list is empty when the words were not read.
- `evaluation_date` is the day of the answer. When a date comes, the answer changes on that
  day, without a sync.

Only ISO dates, periods between two of them, and the phrases that leave the start open are
read. No date is guessed from other words, so quote `source_text` instead. The status words
are those of `get_temporal_events`. There a `commencement_status` is that of one entry, an
amendment or a provision that the entry names itself, and it has neither `about` nor
`commencement_about`. An act can start in parts, so it has `partly_in_effect` as one more
word, and its reasons are a list.

- **A whole act.** `get_law` puts a **Commencement notice** in front of the text; see below.
- **A hit** of `search_laws`, `search_body`, `semantic_search` or `list_recent_changes`
  carries the status without the object, as `commencement_status`, and beside it
  `commencement_about`, which is always `act_as_a_whole`. A hit of `semantic_search` names a
  section, and the status is that of the act and not of the section. `list_sections` returns
  bare rows and has no place for it.
- **With `recorded_at`** the object holds `about`, the `source_text` and the `dates` of that state.
  Nothing is evaluated (ADR-0011 point 7), so a hit of `search_body` carries nothing.
- **When the keys are missing**, nothing is known. The manifest was written by an engine
  before the words were kept, or the answer leads to no single act. Every answer is then the
  same as before the keys existed. A local regulation never has them.
- **No other tool evaluates the start of an act.** The text of `get_law_at` has no notice,
  `search_eu_implementations` lists acts without a status, and an error that lists the
  sections of an act does not say whether the act has started. `date_in_force`, in the front
  matter of a text and in the `metadata_changes` of `diff_law_versions`, is the date that the
  source's words begin with, and it is about the act as a whole too.
- **An older corpus** does not know a date that was decided later. `corpus_status` says how
  old it is.

### `get_law(slug)`

Return the full Markdown of a Norwegian law or regulation.

- **`slug`** — the human-readable kortform identifier, e.g. `skatteloven`, `opplæringslova`, `trafikkforskriften`. Use `search_laws` or `list_recent_changes` to discover valid slugs. A local regulation is addressed `<authority_id>/<slug>` or by its `lf-`/`lk-` id instead — see [Local regulations](#local-regulations-adr-0016).

**Ambiguous slugs (issue #243).** Slug collisions are resolved per dataset at render time, so a lov and a forskrift can carry the same slug — the corpus has one such pair, `bergverksordning-for-svalbard`. Every slug-taking tool (`get_law`, `get_section`, `list_sections`, `get_eu_basis`, `get_law_at`, the `recorded_at` state views, …) then raises `AmbiguousSlugError` (a `CorpusNotFoundError`) instead of silently serving one of them: `slug 'bergverksordning-for-svalbard' names 2 current documents: <doc_id> (lov), <doc_id> (forskrift); no tool accepts a doc_id yet, so none of them can be fetched by slug — search_laws lists them all with their doc_id and dataset`. `search_laws` still returns both records; `search_body` and `semantic_search` report no hits under an ambiguous slug, because a hit there could not be followed up by slug. A type-qualified address is the deliberate follow-up, not a hidden precedence rule.

**Temporal notice (ADR-0009 T0).** When the source marks amendments in the act as announced
but not yet in force, pending a delegated commencement, or never brought into force, a
**Temporal notice** block is appended after the legal text and evaluated against today's
date on the Norwegian calendar. Real output, `get_law("advokatloven")` against
`lovverk 24ce112aa` on 2026-08-18:

```markdown
---

**Temporal notice — law not in force (evaluated 2026-08-18).**
The source marks the following as announced amendments or provisions not in force; announced text is not part of the consolidated law above. The evaluation date is an explicit input of this notice (ADR-0009 T0).

- § 73: announced amended by 20 juni 2025 nr. 82 (i kraft fra den tid Kongen bestemmer) — no commencement date exists (pending_indeterminate)
- § 41: never brought into force — «1 Tredje ledd er ikke satt i kraft (i kraft fra den tid Kongen bestemmer).»
- § 42: never brought into force — «1 Andre ledd andre punktum er ikke satt i kraft (i kraft fra den tid Kongen bestemmer).»
```

The block is absent when the server reads no such mark. It reads the changes that laws make,
and nearly none of those that regulations make. Text listed in it is **not part of the law in
force** — do not present it as such (ADR-0009 §3b). `get_section` carries the same
information as a structured `temporal_notice` field; see below.

**Commencement notice.** When the act has not started, or has started only in part, a block
quotation stands between the front matter and the text. The same holds when the source
states the start in words that are not evaluated, or when a period it states has ended. It
quotes the source. From `get_law("forvaltningsloven")` on 2026-12-24:

```markdown
> **Commencement notice (evaluated 2026-12-24): the start that the source states has not been reached.** The source says («I kraft fra»): «Kongen bestemmer». Status: `not_in_effect` (`left_open_by_source`). The status is about the start of the act as a whole. It does not say whether a single provision has started, whether the act or a provision has been repealed or is valid, or whether the act applies to a case.
```

There is no block when every stated date has been reached, and none when the source states
no start. The words are those of [`act_commencement`](#the-start-of-an-act-act_commencement).

**Sample call:** `get_law("skatteloven-sktl")`

**Sample output** (truncated):

```markdown
---
id: nl-19990326-014
slug: skatteloven-sktl
type: lov
title: Lov om skatt av formue og inntekt (skatteloven)
short_title: Skatteloven (sktl)
ministry: ["Finansdepartementet"]
date_in_force: "2000-01-01"
last_updated: "2024-12-20"
source_provider: Lovdata
source_license: NLOD 2.0
...
---

# Lov om skatt av formue og inntekt (skatteloven)

## Kapittel 1. Alminnelige bestemmelser

### § 1-1. Lovens virkeområde
...
```

The frontmatter carries the law's metadata and provenance; the body is the legal text rendered as Markdown.

### `get_section(slug, section_id, occurrence=None, recorded_at=None)`

Return a single ``§`` section of an act — the surgical alternative to `get_law` when the user wants just one paragraph (e.g. *"What does § 5-12 of Skatteloven say?"*). Cheaper for the AI's context window than fetching the whole law.

- **`slug`** — the act's slug (same as for `get_law`).
- **`section_id`** — the bare numeric / hyphenated identifier. Examples: `"5-12"`, `"1"`, `"5-12a"`. Norwegian acts use `§ N` for single-chapter acts and `§ N-M` (chapter N, section M) for multi-chapter acts; both work. The obvious variants — leading `§` (`"§ 5-12"`), trailing dot (`"5-12."`), surrounding whitespace — are normalized to the bare id rather than erroring; the response always carries the canonical bare form.

**Sample call:** `get_section(slug="skatteloven-sktl", section_id="5-12")`

**Sample output:**

```json
{
  "slug": "skatteloven-sktl",
  "section_id": "5-12",
  "heading": "§ 5-12. Naturalytelse",
  "parent_chapter": "Kapittel 5. Alminnelig inntekt – bruttoinntekter",
  "layer": "main",
  "body": "(1) Med naturalytelse menes enhver økonomisk fordel som ytes i annet enn kontanter...\n\n(2) Verdien av naturalytelser fastsettes etter [§ 5-3](lov/1999-03-26-14/§5-3)...",
  "cross_references": [
    {
      "text": "§ 5-3",
      "target_slug": "skatteloven-sktl",
      "target_section_id": "5-3",
      "valid": true,
      "reason": null
    }
  ],
  "temporal_notice": null,
  "act_commencement": {
    "about": {
      "subject": "act_as_a_whole",
      "does_not_determine": [
        "provision_commencement",
        "legal_validity",
        "provision_in_corpus",
        "citation_validity",
        "applicability"
      ]
    },
    "source_text": "2000-01-01",
    "commencement_status": "in_effect",
    "status_reason": null,
    "dates": ["2000-01-01"],
    "evaluation_date": "2026-12-24"
  }
}
```

`act_commencement` says whether the act as a whole has started, and nothing about this
section; see [The start of an act](#the-start-of-an-act-act_commencement). `temporal_notice`
is about what the source marks in this one section. A `null` there says nothing about the
start of the act.

The `temporal_notice` field (ADR-0009 T0) is **always present** and usually `null`. It is
non-null when the source marks something in *this* section as not in force at the evaluation
date: an announced amendment, a commencement date that has not arrived, a delegated
commencement with no date at all (`pending_indeterminate`), or a provision never brought
into force.

**What `null` does not say.** It says that the server read no such mark, and not that the
section is in force. The notice reads the changes that laws make. One that a regulation makes
is read only where the source names the regulation without a link, which is rare: on
2026-12-28, 757 sections of regulations announce a change that has not started and have
`null`, and 8 have a notice. § 2 a of `forskrift-om-bruk-av-bilbelte-mv` is a heading and one
note: "Tilføyes ved forskrift 3 nov 2026 nr. 2260 (i kraft 1 jan 2027)". Its
`temporal_notice` is `null`, its citation is valid, and its act, of 1979, is `in_effect`. A
few notes in laws are not read either: § 24 of `advokatloven` says "Ikke i kraft (i kraft fra
den tid Kongen bestemmer)" and has `null`. So read the notes in `body` before you say that a
section is in force.

**Sample non-null notice** — a real response, `get_section(slug="advokatloven", section_id="73")`
against `lovverk 24ce112aa`, evaluated 2026-08-18:

```json
{
  "temporal_notice": {
    "evaluation_date": "2026-08-18",
    "events": [
      {
        "provision": "§ 73",
        "scope": "provision",
        "kind": "amended",
        "announced": true,
        "amending_act": "20 juni 2025 nr. 82",
        "amending_act_ref": "lov/2025-06-20-82",
        "marker_class": "pending_indeterminate",
        "commencement_kind": "pending_indeterminate",
        "commencement_instrument": null,
        "provenance": "source_explicit",
        "valid_from": null,
        "raw_marker": "(i kraft fra den tid Kongen bestemmer)",
        "source_note": "Tilføyd ved lov [21 juni 2024 nr. 46](lov/2024-06-21-46). **Endres** ved lov [20 juni 2025 nr. 82](lov/2025-06-20-82) (i kraft fra den tid Kongen bestemmer).",
        "source_line": 29
      }
    ],
    "never_in_force": []
  }
}
```

`never_in_force` carries provisions the source says were never brought into force at all —
`advokatloven` § 41 and § 42 each have one, visible when the whole act is served rather than
this single section.

Text listed under `events` or `never_in_force` is **not part of the law in force** — do not
present it as such (ADR-0009 §3b). The evaluation is made at serving time against the
Norwegian calendar day; the date used is stated in the payload rather than left implicit.
`get_law` carries the same information as a **Temporal notice** block appended after the
legal text. `get_law_at` is deliberately untouched, because a point-in-time query already
names its own date. With `recorded_at` set (below), `temporal_notice` instead reads
`{"status": "not_evaluated", ...}`: no in-force evaluation is performed against a
historical corpus state, and `recorded_at` is never used as an evaluation date
(ADR-0011 point 7).

The `cross_references` field (Sprint 9 PR-B3.5) lists the sections the body refers to, in the order of the text and once per target, each already looked up. There are two kinds:

- **A link to a section**, `[§ 5-2](lov/1969-06-13-26/§5-2)`, is checked where it points. Its target names the act and the section, whatever the words around it say (#1034); `text` is the text of the link. The two texts of the Constitution share a date: a link to `lov/1814-05-17` that stands in one of them means that text.
- **Any other `§`** is left to the words around it. The words directly beside it can say that it is no section of the current act, and then it is not looked up there (see below). Otherwise it is looked up in the act whose slug stands within ~80 characters of it, else in the current act. That is a guess, so it can confirm a section but never deny one. The `§` in the text of a link to a whole act, `[våpenlova § 17](lov/2018-04-20-7)`, is looked up in that act in the same way.

| `valid` | `target_slug` | What it says |
| --- | --- | --- |
| `true` | the act | The act has the section `target_section_id`; `reason` is `null`. |
| `false` | the act | A link names a section its act does not have. |
| `null` | the act | The act has a heading the parser cannot read (`### [§ 6-13](…). Opphold utenfor hjemmet`), so a section missing from its list may still exist. |
| `null` | `null` | A link names an act that cannot be looked up here, for example because it was repealed, any other `§` is not in the act it was looked up in, or it was not looked up at all. `reason` says which. |

The link `[§ 4](lov/1903-06-09-7/§4)` in `skipssikkerhetsloven`, for example, points at an act the corpus does not hold:

```json
{
  "text": "§ 4",
  "target_slug": null,
  "target_section_id": "4",
  "valid": null,
  "reason": "the link names lov/1903-06-09-7, and no current document can be looked up for it in this corpus state, so its sections cannot be checked here"
}
```

A `§` that is no link to a section is not looked up, and has both `null`, when the words beside it make it

- **an earlier number**: *"(i kraft 1 jan 2019, tidligere § 32)"*, *"tidligere § 4 og § 5"*, *"tidligere del av § 3-1"*. Today's § 32 is another provision. The reason is `the text calls this an earlier number, not a section of today`.
- **a section of another act named in words**: *"regnskapsloven § 2-7"*, *"avtaleloven av 31 mai 1918 § 28"*, *"§ 3-6 annet ledd i forskrift om opptak"*, *"forvaltningslovens andre kapittel, «Om ugildhet», § 6"*, and in a regulation *"lovens § 16"*, the law it was made under. The reason quotes the words: `the text names another act beside it, 'regnskapsloven', so it was not looked up`. They are not turned into a slug, since `straffeloven` may be the act of 1902; only an exact slug among them is looked up. One act counts for a whole list (*"§ 3, § 5 og § 7 i lov om X"*).

**A link on that name says which act is meant**, whatever the words are: `§ 11 i [forurensningsloven](lov/1981-03-13-6)` and `[lov 11. juni 1993 nr. 101](lov/1993-06-11-101) om luftfart § 13a-1` are looked up in the act the link points at, and a list that a link begins or ends goes on in the act of that link. If that act is not current here, the answer is `null`.

*"denne loven"*, *"§ 5 i forskriften her"*, *"loven"* in a law, *"forskriften"* in a regulation and the act's own name mean the current act. One `§` can stand twice in the list, as an earlier number and as a section of today. In *"§ 28 i"* right before the act, the `i` is read as the preposition when the act has a § 28.

Use this list to decide whether a referenced section is safe to quote without a follow-up `validate_citation` call. `null` is no denial: find out which act is meant and look the section up there. The field is an empty list when the body refers to no section.

Limitations: a `§` without a link whose act is named further away than directly beside it, or in words that do not look like the name of an act (*"§ 16 i ministerens bekjentgjørelse"*), is looked up in the current act, and may false-positive validate there when that act has a section with the same number. A link is checked where it points also when the text calls it an earlier number (*"tidligere [§ 19](…)"*). In a regulation whose groups of sections bear the numbers of its law (`§ 8-14` above `§ 8-14-1`), a `§ 8-14` that means the law may be confirmed as the regulation's own. Chapter references (`kapittel 4`), and the `§` of another act in the text of a link (`[forskrift etter jordlova § 11](forskrift/…)`), are not extracted; paragraph qualifiers (`første ledd`) are not checked. `validate_citation` remains the off-ramp for ambiguous cases.

If the section is unknown the error message lists the act's available section ids in natural order (so `5-2` < `5-10`, not lexicographic) — the AI can recover without an extra `get_law` call. An act with more than 60 `§` (folketrygdloven has several hundred) lists only the requested chapter's ids, or the chapter numbers when that chapter has none, plus the total and a pointer to `list_sections`: the full inventory cost thousands of tokens per rejected citation. The same message is `validate_citation`'s `reason`.

**`recorded_at`** *(optional, ISO `YYYY-MM-DD`, ADR-0011)* — answer from the corpus state
at UTC end-of-day on that date instead of the current state. This is **transaction time**:
what the corpus *recorded* then, never which law was legally in force then (the
legal-validity axis is a separate future capability). The response then also carries
`recorded_at`, `corpus_commit` — the resolved global state commit; equal `corpus_commit`
values across calls prove a set of answers shares one state — and `xml_hash`.
Cross-references are validated against that state's own indexes, never today's. Dates
before the corpus start (2026-04-22) fail with an explicit boundary outcome; future dates
are refused; an act ingested after the date is a plain not-found *in that state*, with a
`get_law_history` hint.

**Names under `recorded_at`.** `get_section`, `validate_citation`, `verify_quote` and
`get_temporal_events` read a name as of that day: the slugs and short names of that state
come first, and the files of that day say whose abbreviation `aml.` was. A slug or short name
of today that the state does not know is then looked up by its act's id; if the state holds
the act, the answer reports what it was called then in
`slug`, and all but `verify_quote` add the name you passed as `mapped_from_slug`;
`validate_citation` spells it as in a slug (`plan-og-bygningsloven`). An exact slug, of that
day or of today, counts before any short name, as it does without a date.

`validate_citation` reads two names of one act as one act, also when one of them is of that
day and the other of today: `nl-19990326-014 (skatteloven) § 5-12`. A name that means several
acts today, or an act the state does not hold, is never passed over: either the citation is
refused, or the name comes back in `not_checked`.

On 2026-04-26, the first day, the corpus had no slugs and named every act by its id, so
`slug` is that id (`nl-19990326-014`). That state knows no act by name either: in
`cross_references` a linked reference leads to its act all the same, and a § without a link
that names another act stays open (`valid: null`).

A name can change hands. `mineralloven` was the act of 2009 until 2026-06-30 and is the act
of 2025 since. When the act that answered is not the act the current tools serve under the
same name, the answer says so:

```json
"identity_notice": {
  "requested_doc_id": "nl-20250620-107",
  "served_doc_id": "nl-20090619-101",
  "served_title": "Lov om erverv og utvinning av mineralressurser (mineralloven)",
  "reason": "address_held_by_another_act"
}
```

`requested_doc_id` is the act the name means today, `served_doc_id` the act the answer is
about. The key is absent when both are the same act, when the name means no act or several
today, and always without `recorded_at`. To read one act at a date whoever held its address
then, use `get_law_at`.

### `list_sections(slug)`

List an act's table of contents: every `§` section id and heading, in document order. The navigation companion to `get_section` — when the AI doesn't know the exact section id, the TOC answers *"which section of Skatteloven covers X?"* without pulling the whole act through `get_law` (hundreds of KB for the big codes).

- **`slug`** — the act's slug (same as for `get_law`).

**Sample call:** `list_sections(slug="skatteloven-sktl")`

**Sample output** (truncated):

```json
[
  {
    "section_id": "1-1",
    "heading": "§ 1-1. Virkeområde",
    "parent_chapter": "Kapittel 1. Alminnelige bestemmelser",
    "layer": "main"
  },
  {
    "section_id": "5-12",
    "heading": "§ 5-12. Naturalytelse",
    "parent_chapter": "Kapittel 5. Alminnelig inntekt – bruttoinntekter",
    "layer": "main"
  }
]
```

`section_id` feeds straight into `get_section`. Empty list when the act has no `§` sections. Unknown slug raises with near-miss suggestions and a pointer to `search_laws`.

`layer` classifies the document region a section sits in, from its governing chapter heading: `main` (the act's own body), `vedlegg` (an appendix — often normative, sometimes with its own `§` numbering that legitimately collides with the main body's), or `veileder` (embedded guidance whose headings mirror the act's sections without being provisions). Everything stays addressable and occurrences are unchanged; the field exists so a consumer can tell a genuine duplicate provision from a commentary echo — before it, an embedded *Veileder* chapter made `byggeforskrift-for-longyearbyen § 2` look like a duplicated provision. The rule is conservative: only chapters announcing themselves as `Vedlegg …`/`Veileder …` leave `main`.

### `get_law_history(slug)`

Return the per-act change history as structured JSON. Each event has `date`, `commit`, `type` (`added` / `updated` / `renamed` / `removed`), commit `subject`, optional `from_path` / `to_path` for renames, and optional `lines_added` / `lines_removed`. Newest first.

**Sample call:** `get_law_history("skatteloven-sktl")`

**Sample output:**

```json
{
  "schema_version": 1,
  "slug": "skatteloven-sktl",
  "doc_id": "nl-19990326-014",
  "events": [
    {
      "date": "2026-04-27",
      "commit": "0c40d0b",
      "type": "renamed",
      "subject": "migration: rename 4522 documents to slug-based filenames",
      "from_path": "lover/nl-19990326-014.md",
      "to_path": "lover/skatteloven-sktl.md"
    },
    {
      "date": "2026-04-26",
      "commit": "57c3052",
      "type": "added",
      "subject": "sync: 4522 new, 0 changed, 0 removed",
      "lines_added": 1284
    }
  ]
}
```

### `get_temporal_events(slug, section_id?, recorded_at?, valid_at?)`

Return the source-derived temporal events of one act — amendments, insertions and repeals with their commencement facts, plus never-brought-into-force markers and the parser's non-fatal `problems` residue (ADR-0012). This is the event-level layer: it answers *"what amendment events does the source state for this act, and had each taken effect by a given date?"* It does **not** answer *"was this provision in force at date X?"* — that requires composing events into norm-identity-aware validity intervals, which no tool on this surface supports yet.

**Scope:** acts (`lover`) only — the dataset ADR-0012's feasibility measurement covered. Asking about a forskrift is a typed unsupported-scope error, not an answer; regulation serving (T5) follows its own measurement.

**One pinned state.** Every answer is derived from ONE resolved corpus commit — the committed HEAD for a live call, never the working tree — and names it: `corpus_commit` and `xml_hash` are always present, so the facts, the horizon and the reconciliation verdict all speak for the same immutable state. Derivation reads that commit's **raw** Markdown (frontmatter and heading included), so every event's `source_line` is a line of the corpus file itself.

- **`slug`** — the act's slug, same as `get_law`.
- **`section_id`** (optional) — narrow to events the parser attributed to that provision label: "events attributed to § X", *not* "all temporal events affecting § X". Events at enclosing scopes (chapters, parts) are never expanded into their provisions, and `problems` are never narrowed. An unknown section fails with the act's available ids.
- **`recorded_at`** (optional, ISO `YYYY-MM-DD`) — derive from the corpus state at UTC end-of-day on that date: the events the corpus *knew* then. The response then also echoes `recorded_at`; names are read as of that day and may add `identity_notice` (see `get_section`). This is the one tool where a historical state *is* evaluated — because `valid_at` is a separate, explicit parameter, `recorded_at` never has to double as an evaluation date.
- **`valid_at`** (optional, ISO `YYYY-MM-DD`) — evaluate every served event and marker at that date. Each then carries `commencement_status: in_effect | not_in_effect | indeterminate` and a nullable `status_reason` — *did this event take effect by `valid_at`?* For a repeal, `in_effect` means the repeal operates, which entails the provision does not. `indeterminate` is a verdict: the source supports no answer. Future dates are legal (see the horizon below). Both dates may be supplied together; each drives exactly one axis.

**Knowledge horizon (ADR-0012).** Evaluation is bounded by the serving state's knowledge horizon — the author date of its corpus commit (HEAD's for a live call), echoed as `knowledge_horizon` whenever `valid_at` is present. A source-dated event answers for any `valid_at`; an open-ended fact (pending delegated commencement, relative or absent markers, never-in-force statements) evaluated *past* the horizon is `indeterminate` with `status_reason: beyond_knowledge_horizon` — an old state never certifies what was decided after it. Without `valid_at` no evaluation is performed and no clock is consulted.

**Reconciliation.** Every successful response carries `reconciliation: attested | unattested`. `attested` means the build-time gate proved the parser-visible note count against the source XML for exactly this corpus state and parser version. `unattested` means **no recorded proof exists for this state** — typically one predating the gate; the events are still the exact deterministic parse of that state's body. The registry travels as git notes (`refs/notes/temporal-attestations`), which a plain `git clone`/`pull` never fetches — so a checkout whose registry was never synchronised gets a **typed error**, never a false `unattested`. `lovspor fetch-corpus` configures and fetches the ref on every supported clone and update (see `operations.md`).

**The gate epoch (ADR-0012 Amendment 1).** `unattested` is only ever served for a state that *predates the gate*. Each temporal parser version has one immutable **gate-epoch record** in `refs/notes/temporal-attestations-epoch` — the start of the first production sync run that ran the reconciliation gate under that version — which the same glob refspec transports. The verdict for a served state is decided in this order, by the author date of its corpus commit (HEAD's for a live call):

1. registry not synchronised, unreadable or corrupt — including an unparseable or duplicated epoch record: typed `AttestationError`;
2. an attestation for this state and parser version: `reconciliation: attested` (on either side of the epoch);
3. no epoch record for the serving parser version: typed `AttestationError`, naming the operator action (`lovspor temporal-epoch … backfill`, see `operations.md`);
4. author date **before** the epoch: `reconciliation: unattested`;
5. author date **at or after** the epoch with no attestation: typed `UnattestedGateStateError` — a gate-eligible state the gate refused, has not reached yet, or never attests (a sync run's per-document intermediate commits). Its message starts `unattested gate-era state:` and names `corpus_commit`, the parser version and the epoch. It is not an `AttestationError`: the channel works and says this state is unproven.

**Outcomes stay distinct:** unknown act (naming the requested date and `corpus_commit` when historical); unknown section (listing the act's inventory); `events: []` as a *successful* answer ("no amendment facts attributed"); a typed derivation failure for a document whose commencement marker the parser does not recognise — never a partial or guessed answer; the scope error above for a forskrift; the evidence-channel `AttestationError`; and the gate-era `UnattestedGateStateError`.

The tool's own description (its docstring, served to clients) names this outcome since `tool-surface-v6` (`benchmarks/llhb/runner/tool-surface-v6.json`, issue #440); under v5 it was documented here only, because descriptions are part of the frozen LLHB apparatus whose hash covers them. No input or output schema changes — the new outcome is an error, never a response shape.

**Sample call:** `get_temporal_events("advokatloven", section_id="73", valid_at="2026-08-15")`

**Sample output** (real output against `lovverk` commit `ada6d5fa`, HEAD of a local clone from 2026-08-19; note the mixed note serving two events — an insertion with no commencement marker, evaluated `indeterminate`, and an announced pending amendment, `not_in_effect` within the horizon — while `problems` stay corpus-wide despite the narrowing, and `source_line` 710 is the actual line of `lover/advokatloven.md`):

```json
{
  "slug": "advokatloven",
  "section_id": "73",
  "temporal_parser_version": 1,
  "events": [
    {
      "provision": "§ 73",
      "scope": "provision",
      "kind": "inserted",
      "announced": false,
      "amending_act": "21 juni 2024 nr. 46",
      "amending_act_ref": "lov/2024-06-21-46",
      "marker_class": "absent",
      "commencement_kind": "unknown",
      "commencement_instrument": null,
      "provenance": "deterministically_derived",
      "valid_from": null,
      "raw_marker": null,
      "source_note": "Tilføyd ved lov [21 juni 2024 nr. 46](lov/2024-06-21-46). **Endres** ved lov [20 juni 2025 nr. 82](lov/2025-06-20-82) (i kraft fra den tid Kongen bestemmer).",
      "source_line": 710,
      "commencement_status": "indeterminate",
      "status_reason": null
    },
    {
      "provision": "§ 73",
      "scope": "provision",
      "kind": "amended",
      "announced": true,
      "amending_act": "20 juni 2025 nr. 82",
      "amending_act_ref": "lov/2025-06-20-82",
      "marker_class": "pending_indeterminate",
      "commencement_kind": "pending_indeterminate",
      "commencement_instrument": null,
      "provenance": "source_explicit",
      "valid_from": null,
      "raw_marker": "(i kraft fra den tid Kongen bestemmer)",
      "source_note": "Tilføyd ved lov [21 juni 2024 nr. 46](lov/2024-06-21-46). **Endres** ved lov [20 juni 2025 nr. 82](lov/2025-06-20-82) (i kraft fra den tid Kongen bestemmer).",
      "source_line": 710,
      "commencement_status": "not_in_effect",
      "status_reason": null
    }
  ],
  "never_in_force": [],
  "problems": [
    {
      "kind": "mixed_kind_note",
      "provision": "§ 73",
      "source_line": 710,
      "raw_value": "Tilføyd ved lov [21 juni 2024 nr. 46](lov/2024-06-21-46). **Endres** ved lov [20 juni 2025 nr. 82](lov/2025-06-20-82) (i kraft fra den tid Kongen bestemmer)."
    },
    {
      "kind": "non_commencement_marker",
      "provision": "§ 74",
      "source_line": 716,
      "raw_value": "(tidligere § 73)"
    }
  ],
  "valid_at": "2026-08-15",
  "knowledge_horizon": "2026-08-19",
  "reconciliation": "unattested",
  "corpus_commit": "ada6d5fa1d78fb84fe35d5a76b999af01ed5fc05",
  "xml_hash": "82fb01e512dfb370a2a15be4fc7a6be0eb1f3ae164929dd10d85d4ca40334a91"
}
```

### `get_law_at(slug, target_date)`

Time-machine companion to `get_law`: returns the full Markdown of a law as the corpus recorded it at the end of a given UTC calendar date. Use it to anchor an answer to a specific past corpus state — e.g. *"what did this corpus serve for Skatteloven on 2026-05-01?"*, or reproducing what a consumer saw before a recent update.

**Temporal contract (ADR-0002):** the result represents the version available in the Lovspor corpus at the end of the specified UTC date. It does not establish which legal provisions were legally in force on that date. Corpus history starts when Lovspor first recorded the document; earlier states are not retrievable (asking for a date before an act entered the corpus is an error, not an approximation). The `date_in_force` frontmatter field is descriptive metadata and is not used to reconstruct validity history.

- **`slug`** — the act's *current* slug, at every date. The answer is always about the act that holds it today, found by its id: whatever its file was called on that date (Sprint-4 slug migration, a later Lovdata kortform change, a suffix like `-2` that has gone since), and never the text of another act that held the address before it.
- **`target_date`** — ISO date `YYYY-MM-DD`. End-of-day UTC semantics: `"2026-04-15"` returns the version current at 23:59:59 UTC on April 15. Future dates are refused with a `ValueError` because they are almost always typos; use `get_law(slug)` for the current version.

Output mirrors `get_law`: YAML frontmatter (as it was at that revision — `retrieved_at`, `xml_hash`, `eu_basis`-or-absent reflect that point in time, not today's manifest) followed by the legal text in Markdown.

**Sample call:** `get_law_at("skatteloven-sktl", "2026-04-26")`

**Sample output** (truncated; pre-Sprint-4 era — note the absence of the `slug:` field that the Sprint 4 migration added):

```markdown
---
id: "nl-19990326-014"
type: "lov"
ref_id: "lov/1999-03-26-14"
title: "Lov om skatt av formue og inntekt (skatteloven)"
short_title: "Skatteloven – sktl"
language: "nb"
...
```

Raises if the slug is unknown or if the corpus did not hold the act on `target_date` — it first appeared later, or was out of the corpus that day. The error message points to `get_law_history` so the AI can find the earliest available date, and when another act held the address then it names that act: `law 'psykisk-helsevernforskriften' did not exist in the corpus on 2026-06-01; call get_law_history('psykisk-helsevernforskriften') to see when it first appeared. Another act held its address that day: sf-20111216-1258 (…)`. A corpus state that lists the act without its text, or a repository git cannot read, is a `StateIntegrityError`, never an absence.

### `list_law_versions(slug)`

Companion to `get_law_at`: lists the dates on which the act had distinct content versions. Each entry is a moment when the act's content actually changed — pure filename renames are filtered out because they don't yield different `get_law_at` output.

Returns oldest-first so the AI can reason about the timeline naturally (initial appearance → updates → today). Each entry has `date` (ISO `YYYY-MM-DD` — feed straight into `get_law_at`), `commit` (short SHA), `type` (`added` | `updated`), and `lines_added` / `lines_removed` (may be `null` for legacy bulk-mode commits).

Listed dates are the UTC dates on which the Lovspor corpus recorded a content change — not entry-into-force dates. They do not establish when a provision became legally applicable (ADR-0002).

**Sample call:** `list_law_versions("skatteloven-sktl")`

**Sample output:**

```json
[
  {
    "date": "2026-04-26",
    "commit": "57c3052",
    "type": "added",
    "lines_added": 3867,
    "lines_removed": 0
  }
]
```

Raises if the slug is unknown or if the corpus pre-dates the Sprint 5 history layer (no `history/<slug>.json`).

### `diff_law_versions(slug, date_a, date_b)`

What changed in an act between two dates, section by section. Builds on `get_law_at` + `list_law_versions`: rather than fetching one historical version, it resolves both dates to their commits and compares them. `date_a` is the "before" side (a later `date_a` yields a reverse diff); future dates are refused.

`sections` lists every added / removed / changed `§` section with a stdlib unified diff of its heading and body; sections identical on both dates are omitted. `resolved_commit_a` / `resolved_commit_b` report which commits the two dates actually mapped to — a date rarely coincides with the day the law changed.

**Read `comparison` first.** The section list alone does not tell a change of the law from a new rendering, and text that stands in no section is not in it. `comparison` is always present, and its `kind` says what the two versions differ in:

| `kind` | Source document | What differs |
|---|---|---|
| `identical` | the same, or not known | nothing |
| `rendering_only` | the same | only how the corpus renders it, **not the law**: `summary` is 0/0/0, `sections` is empty, and `rendering_differences` says how many sections look different |
| `metadata_only` | another, or not known | header fields only |
| `source_changed` | another, or not known | the text, as far as the file shows it |

- `explanation` — the result in one or two sentences, to be read and passed on. It says when `source_changed` comes with nothing listed anywhere, because the source changed in something the corpus does not show, or because the text differs only in where a section stands, the level of a heading or blank lines. It also says when listed differences, added and removed sections included, may come from the rendering and not from the law, and that a `rendering_only` version may show text the other left out.
- `source_hash_a` / `source_hash_b` — the hash of the source document each version was rendered from; `null` when the file carries none.
- `renderer_version_a` / `renderer_version_b` — the renderer that wrote each version, from the corpus manifest of that day; recorded since 2026-07-10, `null` before. `renderer_changed` is `null` when either is. With `source_changed` and a `renderer_changed` that is not `false`, `sections` may hold mere rendering differences beside changes of the law, and the answer cannot tell them apart. Older renderers left some headings and text out, so a section listed as added may have been in the law all along. A new rendering seldom falls on a date that `list_law_versions` names. So compare such a date with the day before the next one, and that day with the next date: a rendering that came in between stands in the first answer, and the change of the law in the second.
- `doc_id_a` / `doc_id_b` — the id each file carries.
- `metadata_changes` — the header fields that differ, each with `before` and `after`: a `date_in_force` that was `null` and is a date now, a changed `title`, another `ministry`. `null` means that the header says nothing; a field left out, `null` and an empty list count as the same. When the corpus fetched the document is not listed.
- `text_outside_sections` — the lines no section holds: the title, the chapter headings, and text before the first section or directly under a chapter heading, where annexes and their tables often stand. `lines_removed` and `lines_added` count every such line, blank ones left out. `unified_diff` ends at the last whole line within 20,000 characters, and `truncated: true` says that it does not show all the lines counted. For `rendering_only` it is empty.
- `rendering_differences` — `null` for every other kind.

The temporal contract of `get_law_at` (ADR-0002) applies to both sides: each resolves to the version available in the Lovspor corpus at the end of the given UTC date, and the diff shows how the corpus record changed — not when the law became legally applicable. The response restates this machine-readably: `temporal_basis` is always `"corpus_history"`, `cutoff_timezone` is always `"UTC"`, and `legal_validity_determined` is always `false`.

**Sample call:** `diff_law_versions("skatteloven-sktl", "2026-08-01", "2026-12-01")`

**Sample output** (the shape; the values are invented):

```json
{
  "slug": "skatteloven-sktl",
  "date_a": "2026-08-01",
  "date_b": "2026-12-01",
  "resolved_commit_a": "57c3052e1b…",
  "resolved_commit_b": "9a1f3c8d04…",
  "temporal_basis": "corpus_history",
  "cutoff_timezone": "UTC",
  "legal_validity_determined": false,
  "comparison": {
    "kind": "source_changed",
    "explanation": "The source document changed.",
    "source_hash_a": "aaaa…",
    "source_hash_b": "bbbb…",
    "renderer_version_a": 8,
    "renderer_version_b": 8,
    "renderer_changed": false,
    "doc_id_a": "nl-19990326-014",
    "doc_id_b": "nl-19990326-014",
    "metadata_changes": {
      "last_change_in_force": { "before": "2026-01-01", "after": "2026-10-01" }
    },
    "text_outside_sections": {
      "lines_removed": 0, "lines_added": 0, "unified_diff": "", "truncated": false
    },
    "rendering_differences": null
  },
  "summary": { "sections_added": 0, "sections_removed": 0, "sections_changed": 1 },
  "sections": [
    {
      "section_id": "5-12",
      "occurrence": 1,
      "heading": "§ 5-12. Naturalytelser",
      "change_type": "changed",
      "unified_diff": "--- before\n+++ after\n@@ -1,2 +1,2 @@\n § 5-12. Naturalytelser\n-Gammel ordlyd.\n+Ny ordlyd."
    }
  ]
}
```

Both sides are the same act, the one that holds the slug today, wherever its file stood on each date. The call raises if the slug is unknown or if the corpus did not hold that act on either date, with the message of `get_law_at`; a different act that held the address is named there, never compared.

### `list_recent_changes(dataset?, since?, limit?)`

List current laws ordered by most recent change first.

- **`dataset`** *(optional)* — `lover` or `forskrifter` (also accepts the full Lovdata keys `gjeldende-lover` / `gjeldende-sentrale-forskrifter`).
- **`since`** *(optional)* — ISO date `YYYY-MM-DD`. Only includes laws whose last change is on or after this date.
- **`limit`** *(default 20)* — max results. Must be non-negative.

Each row also carries `commencement_status` and `commencement_about` when the manifest holds
the source's words. See [The start of an act](#the-start-of-an-act-act_commencement).

**Sample call:** `list_recent_changes(dataset="lover", since="2026-04-01", limit=3)`

**Sample output:**

```json
[
  {
    "slug": "skatteloven-sktl",
    "doc_id": "nl-19990326-014",
    "title": "Lov om skatt av formue og inntekt (skatteloven)",
    "dataset": "lover",
    "last_changed": "2026-04-27",
    "total_changes": 2
  },
  {
    "slug": "opplaeringslova",
    "doc_id": "nl-19980717-061",
    "title": "Lov om grunnskolen og den vidaregåande opplæringa",
    "dataset": "lover",
    "last_changed": "2026-04-27",
    "total_changes": 2
  },
  ...
]
```

### `search_body(query, dataset?, limit?, recorded_at?)`

Search the **full Markdown body** of every current law for a substring (case-insensitive). Complement to `search_laws`: that one matches only manifest metadata (`slug` + `title`); `search_body` scans the actual legal text. Use it when the user asks about a topic that may not appear in any law's title — e.g. *"kryptovaluta"*, *"boligkjøpsmodeller"*, *"kunstig intelligens"*.

- **`query`** — substring to match. Empty / whitespace-only queries return `[]`.
- **`dataset`** *(optional)* — `lover` or `forskrifter` (or the full Lovdata key) to restrict the scan.
- **`limit`** *(default 20)* — max results. Must be non-negative.

**Sample call:** `search_body(query="kryptovaluta", dataset="lover", limit=3)`

**Sample output:**

```json
[
  {
    "slug": "verdipapirhandelloven-vphl",
    "doc_id": "nl-20070629-075",
    "title": "Lov om verdipapirhandel",
    "dataset": "lover",
    "match_count": 4,
    "snippet": "...for kryptovaluta og andre virtuelle eiendeler er regulert i denne paragrafen..."
  }
]
```

Sorted by `match_count` descending, then by `slug` for stable ordering. The snippet is a ~100-char window around the **first** match (whitespace collapsed, leading/trailing `...` if not at the document boundaries).

Each hit also carries `commencement_status` and `commencement_about` when the manifest holds
the source's words. They speak of the act as a whole. See [The start of an
act](#the-start-of-an-act-act_commencement).

**Footnote markers do not break the match.** The corpus reads `fra det tidspunktet[^1] Kongen bestemmer`; searching for that phrase without the marker still finds it. The snippet comes back as the corpus stores it, marker included. Above 2,000 characters the query is matched literally instead, so a marker inside a pasted-paragraph query does break it — that cap bounds the regex compile cost a caller can drive.

**`recorded_at`** *(optional, ISO `YYYY-MM-DD`, ADR-0011)* — search the corpus state at
UTC end-of-day on that date (transaction time: what the corpus *recorded*, not what was in
force). The response is then an envelope `{"recorded_at": ..., "corpus_commit": ...,
"results": [...]}` instead of a bare list, so even zero matches carry the resolved state.
Without the parameter the bare-list shape is unchanged. The first historical search per
state bulk-loads that state's bodies — comparable cost to the live index's own cold start.

**Historical memory (issue #223).** A state's bodies are streamed out of one `git archive`
narrowed to the Markdown files, never captured whole, and kept afterwards only inside a
byte budget: `LOVSPOR_HISTORICAL_CACHE_MIB`, default **256**. Every cached state is
charged 16 MiB (its parsed manifest, ~14 MiB measured) plus its search bodies (~198 MiB
by `sum(getsizeof)` on lovverk `ddb130e71`), and whole states are evicted least recently
used first. The default holds one production state, not two: the hosted unit runs at
~847 MB steady under `MemoryMax=1700M`, and a cold historical search adds the state being
built plus `git archive`'s own peak in the same cgroup. A state whose bodies exceed the
budget is still answered — they live for that one call and are then released — so a
small budget costs a reload per call, never a refusal. Results are identical whether a
state was cached or not; only the time differs. `diff_law_versions` reads the manifests
of both its days through this cache on every call, and `get_law_at` reads that of its day
when git's walk does not end at the act's own text.

**Performance:** the body index is loaded lazily on the first call and stays resident. Measured 2026-07-29 on the renderer-5 corpus (5,913 docs, 113,457,896 characters): **~270 MB peak RSS** — four runs across two machines landed at 247, 271, 278 and 280 MB, so size a droplet from the top of that range, not the bottom. The body strings alone are ~209 MB (`sum(getsizeof)`) plus ~0.8 MB of dict and keys; the rest is the transient load-time peak, which is the part that actually decides whether a small droplet survives the warm-up. Cold load 1.3–1.9 s off a warm page cache. Every call after that is a full scan of that text — ~0.4 s, or ~0.5–0.6 s once the marker-tolerant pass runs over the 18.3% of documents that carry a footnote marker. Server startup stays fast for clients that only query metadata.

### `semantic_search(query, dataset?, limit?, min_score?)`

Top-K cosine semantic search over per-section embeddings. Use when the user's question uses different vocabulary than the law text — e.g. *"renter rights when the landlord doesn't fix things"* finds husleieloven sections about *manglende vedlikehold* even though the user said "rights" and "fix" rather than the Norwegian legal terms. Complement to `search_body` (substring) and `search_laws` (title/slug).

**Important — score is similarity, not relevance.** A high score means the section is *about a similar topic*; it does not prove the section answers the user's question. Always `get_section` the top hits and read the actual text before quoting. If you quote anything verbatim, run `verify_quote` as the final safety check. The recommended pattern is:

1. `semantic_search(query)` → top candidates
2. `get_section(slug, section_id)` for each top hit → read actual text + see `cross_references`
3. `verify_quote(slug, section_id, quote)` if you quote anything verbatim

- **`query`** — natural-language query string. Empty / whitespace-only queries return empty results.
- **`dataset`** *(optional)* — `lover` or `forskrifter` to filter.
- **`limit`** *(default 20)* — max results. Must be non-negative.
- **`min_score`** *(default 0.25)* — similarity floor; hits below it are dropped. Pass `0.0` to see every candidate.

**Sample call:** `semantic_search(query="renter rights when landlord refuses repairs", limit=3)`

**Sample output:**

```json
{
  "results": [
    {
      "slug": "husleieloven",
      "section_id": "5-3",
      "score": 0.71,
      "title": "Lov om husleieavtaler",
      "dataset": "lover",
      "citation_hint": "§ 5-3 husleieloven",
      "heading": "§ 5-3. Utleierens vedlikeholdsplikt",
      "snippet": "Utleieren plikter i leietiden å holde utleid husrom og eiendommen for øvrig i den stand som...",
      "last_changed": "2026-03-14"
    },
    {
      "slug": "husleieloven",
      "section_id": "5-7",
      "score": 0.62,
      "title": "Lov om husleieavtaler",
      "dataset": "lover",
      "citation_hint": "§ 5-7 husleieloven",
      "heading": "§ 5-7. Utbedring av mangel",
      "snippet": "Leieren kan kreve at utleieren retter en mangel dersom dette kan skje uten urimelig kostnad...",
      "last_changed": "2026-03-14"
    }
  ],
  "notice": null
}
```

Each hit also carries `commencement_status` and `commencement_about` when the manifest holds
the source's words. They speak of the act as a whole, and not of the section that the hit names.
See [The start of an act](#the-start-of-an-act-act_commencement).

Score is cosine similarity in `[-1, 1]`; useful matches are usually `> 0.4`. `citation_hint` is a paste-ready `§ <id> <slug>` string for quoting next to a claim; for an act that has not started and has the name of an older one the string gives its year after the slug (see `validate_citation`). `heading` and `snippet` are the section's **actual corpus text** (first ~200 chars of the body), so every hit is self-grounding; `last_changed` is the act's last content change, for currency caveats. Null `heading`/`snippet` mean the hit could not be grounded without guessing: either the embedding `.bin` references a section that no longer exists in the rendered Markdown (corpus drift), or the act has more than one `§` under that id — the hit then carries `ambiguous_section: true` with `occurrence: null`, because the vector store cannot know which occurrence it matched. Verify such hits via `get_section` before trusting them; for the ambiguous case, follow the occurrence-recovery flow under `verify_quote`. Each result row also always carries `occurrence` and `ambiguous_section` — the samples above omit them (and any other null-valued optional field) for brevity, not because they are absent from real responses.

**Sample output (no strong match):**

```json
{
  "results": [],
  "notice": "no sections scored >= 0.25 for this query (best candidate scored 0.22). The corpus has no strong match — do NOT cite a law from memory. Tell the user no strong match was found, or retry with different wording, use search_body for exact keywords, or lower min_score."
}
```

When `results` is empty the `notice` says why — the AI is expected to report "no strong match" instead of substituting training-data memory.

**Requires** an embedding credential — `OPENAI_API_KEY` — in the environment when the MCP server starts. The adapter (OpenAI `text-embedding-3-large`, 3072-dim, the default and currently only supported provider) is built eagerly at startup, so a malformed key fails fast rather than on the first tool call. A missing key, or a misconfigured provider, disables only this one tool with a clear runtime error naming the cause; the other seventeen keep working without any embedding configuration at all.

The provider is selectable via `LOVSPOR_EMBEDDING_*` (see [`docs/embeddings.md`](embeddings.md)). `semantic_search` only searches documents whose recorded **embedding space** matches the configured one: a document embedded by a different model, or one written before the space was recorded, is excluded rather than compared, because comparing vectors across two spaces returns plausible-looking nonsense instead of an error. Exclusions are reported — partial coverage comes back in the `notice` field, and a corpus with no usable document fails with an explanation. The `notice` also counts the documents ranked by vectors of an earlier text: their law was published on a night the new vectors could not be bought, so a provision changed since then can be missing from the results or ranked by its old wording, while `heading` and `snippet` always come from the current text. A document with no recorded space stays excluded until it is re-embedded through the normal keyed sync lifecycle; in the published corpus every current document has carried the recorded identity since the 2026-08-04 regeneration. See [`docs/embeddings.md`](embeddings.md) for the identity rules, the binary corpus format, and the model choice rationale.

**Privacy:** unlike the other seventeen tools, `semantic_search` is **not fully local** — the query text you pass is sent to the OpenAI embeddings API to be embedded (the corpus vectors were computed once at sync time; only your live query leaves the machine, per call). The Norwegian-law corpus is public, but your *question* is not — avoid pasting confidential or client-identifying text into a `semantic_search` query. Every other tool (`get_law`, `get_section`, `search_body`, …) is filesystem-and-git only and never leaves your machine.

**Performance:** the embedding index is loaded lazily on the first call (~5-10 s for the production corpus, ~200 MB resident at 3072-dim int8). Each query embeds via OpenAI (~100-300 ms round-trip) and runs a vectorized brute-force cosine scan (well under 100 ms). Per-call OpenAI cost is fractions of a cent.

If the corpus has no `.bin` files (early bootstrap state) or every `.bin` is from an older model with a different dim (post-migration state), `semantic_search` raises with a remediation message — different errors for different states so the operator sees what to do.

### `validate_citation(citation, recorded_at?)`

Verify that a Norwegian-law citation string actually resolves in the corpus. **Citation-grounding guard** — call this before quoting a citation in a final answer to confirm both the act and the section exist.

- **`citation`** — a free-form citation string of at most 1,000 characters, naming one act and at most one `§`. The parser is permissive about order: `"§ 5-12 skatteloven-sktl"`, `"skatteloven-sktl § 5-12"`, `"§ 5-12 i skatteloven-sktl"`, `"§5-12 skatteloven-sktl"` all work, and `"paragraf 5-12"` is read as `"§ 5-12"`. In `"§ 28 i sivilbeskyttelsesloven"` the `i` right before the act is the preposition: § 28 is checked, and § 28 i only when the act has no § 28. In `"sivilbeskyttelsesloven § 28 i"` it is a letter of the number, and an act without a § 28 i refuses it. A dash in a number (`"§ 14–9"`) is read as § 14-9 when the act has that `§`. An act alone (`"skatteloven-sktl"`) is valid too.

**Sample call:** `validate_citation(citation="§ 5-12 skatteloven-sktl")`

**Sample output (valid):**

```json
{
  "valid": true,
  "slug": "skatteloven-sktl",
  "section_id": "5-12",
  "heading": "§ 5-12. Naturalytelse",
  "reason": null
}
```

**Sample output (valid, with words that were not checked — `"skatteloven-sktl § 5-12 første ledd nr. 2"`):**

```json
{
  "valid": true,
  "slug": "skatteloven-sktl",
  "section_id": "5-12",
  "heading": "§ 5-12. Naturalytelse",
  "reason": null,
  "not_checked": "første ledd nr. 2"
}
```

`valid: true` covers the act and the `§`, never more. Words that nothing looked up — `første ledd`, `bokstav i`, `nr. 2`, another act named further away — come back as written in **`not_checked`**; two separate runs of words are joined with `; `, and a new line within one is written as `|`. The key is absent when nothing was left over. Read it before you repeat the citation: `første ledd` was not confirmed (check the wording with `verify_quote`), and `"forskrift etter skatteloven § 5-12"` is answered for `skatteloven` with `not_checked: "forskrift"`.

**Sample output (invalid — slug not in canonical form):**

```json
{
  "valid": false,
  "slug": null,
  "section_id": "5-12",
  "heading": null,
  "reason": "ambiguous citation: § 5-12 found but no act identifier; many acts have a section by that id"
}
```

The `reason` field is human-readable and the AI can quote it verbatim to explain to the user why the citation couldn't be confirmed. Besides an unknown act, a `§` without an act and a `§` the act does not have, these are refused, because a confirmation would cover something that was not looked up:

| Citation | Answer |
|---|---|
| a second `§`, a list or a range: `"… § 3-4 og § 3-5"`, `"… § 3-4, 3-5"`, `"… § 3-4 til 3-9"`, `"… § 3-4 flg."`, `"… § 3-4 mfl."`, `"… §§ 3-4 og 3-5"` | check one act and one `§` at a time |
| a chapter, an article, an appendix or a number without `§`: `"… kapittel 5"`, `"… artikkel 6"`, `"… 3-4"`, and the English `"… section 3-4"` | write the provision as `§` and its number, or cite the act alone |
| a `§` whose number cannot be read whole: `"… § 5-12ø"` | the same |
| an `i` before another word than the act, when the act has both numbers: `"sivilbeskyttelsesloven § 28 i dette tilfellet"` | it has both § 28 and § 28 i |
| two acts, unless one of them alone stands right at the `§`: `"ekteskapsloven § 5, arveloven"`, `"arveloven (husleieloven) § 5"`, `"kjøpsloven, ikke avtaleloven, § 5"`, `"aksje- og allmennaksjeloven § 5-1"`; also when the corpus does not have the other one (`"arveloven § 5, gravferdsloven"`), or only its title is given (`"Lov om ekteskap § 5 i arveloven"`) | both are named; check one at a time |
| anything else that is named beside an act which does not stand right at the `§`: `"personalhåndboken, arveloven, § 5"`, `"Haagkonvensjonen § 5, arveloven"`, `"arveloven (§ 5 i avtalen)"`, `"§ 5 og arveloven"`, `"§ 5, jf. arveloven"`, `"Vedtak etter arveloven kan påklages etter § 5"` | the `§` can be one of another text. The reason quotes what else the citation says, and gives the citation to send: `"arveloven § 5"` |
| a word right before the name of an act that makes it the name of a former act, a draft or the act of another country, or behind the `§` such a word in brackets or an earlier year: `"den gamle straffeloven § 257"`, `"eldre arvelov § 5, jf. arveloven"`, `"den svenske avtaleloven § 36"`, `"straffeloven § 257 (den gamle)"`, `"straffeloven § 257 (gammel lov)"`, `"straffeloven § 257 av 1902"`. `(opphevet)` behind the `§` can be said of the `§` alone, and is handed back | the act that has the name, with its date. When a later act has the name for its slug on the day asked about, `gamle` and the like fit the earlier one: `"den gamle forvaltningsloven-fvl § 13"` is confirmed. The countries are a list: of another one `"den ungarske arveloven § 5"` is told, but in `"arveloven § 5 (Ungarn)"` the word is only handed back in `not_checked` |
| the title of another act that names a law, or several, or a regulation: `"forskrift til skatteloven § 5-12"`, `"Forskrift om endring av designforskriften § 1"`, `"Forskrift om tvangsmulkt etter anskaffelsesloven § 2"`, `"Forskrift om gebyr etter matloven og dyrevelferdsloven § 3"`, `"Lov om ikraftsetting av straffeloven 2005 § 5"`, `"Lov om visse endringer i arveloven § 5"` | the `§` can be the one of the other act; cite that act by its slug or short name, or the one that the title names alone. `"forskrift etter skatteloven § 5-12"`, `"… gitt med hjemmel i skatteloven § 5-12"` and `"kan gi forskrift om … etter skatteloven § 5-12"` are no such titles: there the `§` is the law's |
| the date or number of another act beside the name or right before the `§`, and, if both are laws or both regulations, right before the name or before the name in brackets: `"straffeloven av 22. mai 1902 nr. 10 § 257"`, `"kjøpsloven (1907) § 3"`, `"arveloven, jf. lov 4. juli 1991 nr. 47 § 5"`, `"med hjemmel i lov 4. juli 2003 nr. 83, ekomloven § 1-4"`, `"lov om elektronisk kommunikasjon av 4. juli 2003 nr. 83 (ekomloven) § 1-4"`. Behind such a title a date counts only with its number: alone it can be the date of a treaty | the act that has the name today, with its own date; a law is told from a regulation of the same date |
| a word for the other kind of act beside the `§`: `"matloven; den aktuelle forskriften § 11"`, and `loven` when only a regulation is named | the act that was named is a law, or a regulation; check one at a time |
| an act by its date and number alone: `"lov 17. juni 2005 nr. 62 § 14-9"` | an act is looked up by its slug or short name |

An act stands **right at** its `§` in `"arveloven § 5"`, `"arveloven kapittel 2 § 5"`, `"arbeidsmiljøloven (aml) § 14-9"`, `"§ 5 første ledd i arveloven"` and `"§ 5 i kapittel 2 i arveloven"`, and in `"§ 5 arveloven"` and `"§ 5 (arveloven)"` when nothing is named before the `§`. It is confirmed then, though the citation speaks of other texts elsewhere, and the other words come back in `not_checked`: `"Etter avtalen gjelder arveloven § 5"`. A sign or a new line parts the two, and so do `særlig`, `jf.` and the like: `"arveloven, § 5"`, `"arveloven (§ 5)"`, `"§ 5, arveloven"`, `"Arveloven > Kapittel 2 > § 5"`, `"arveloven, særlig § 5"`. These are confirmed as long as nothing else is named. A line is a new one when it begins with a capital, a `§` or the mark of a list, or stands behind an empty one, unless the one above ends in a word that calls for the next, such as `etter`, `den gamle` or `i`. Before an empty line an `i` is the letter of the `§`. Words that speak of citing (`se`, `etter`, `hjemmel`), a place in the act, its title and the whole heading of the `§` are nothing else: `"Vern mot usaklig oppsigelse, arbeidsmiljøloven, § 15-7"`. A heading right before the `§` is something else, since a text can have that name: `"Forskrift § 7-12, skatteloven"`. So is any other name, since the check has nothing to compare it with: `"Working Environment Act (arbeidsmiljøloven) § 14-9"` is refused, with the citation to send.

What only holds the name of the act is another text: `"§ 5 i arvelovens forskrift"`, `"§ 5 i arvelovens nye forskrift"`, `"arveloven-avtalen § 5"`, `"«Håndbok til arveloven» § 5"`, and the same title as the name of a link, in italics or in bold type. An appendix has a `§ 5` of its own, so `"førerkortforskriften vedlegg 1 § 41"` and `"§ 41 i førerkortforskriften vedlegg 1"` are refused, and `"førerkortforskriften § 41"` is the form to send. Behind the `§` a new reference begins with `jf.` or `samt`, and with a capital behind a full stop or on a new line: in `"avtalen § 5, jf. nr. 3 i arveloven"` and `"avtalen § 5. Første ledd i arveloven"` the `§` is one of the agreement. Behind a part of the `§` such a word only goes on: `"§ 5 første ledd samt nr. 2 i arveloven"`. A name that is an ordinary word too (`inkl.`, `mfl.`, `sel.`, `hol.`, `fjell.`, and the slugs `fat` and `trafikkregler`) never stands right at a `§`: `"mfl. § 25"` is confirmed, `"Hansen mfl. § 5"` is not.

An address of lovspor.no, alone or in a Markdown or HTML link, names its act, and its `§` if it has one: `"[§ 5](https://lovspor.no/lov/arveloven/)"` is § 5 of `arveloven`. The words of the link are read too. A link that is a `§` is read twice, with what stands before it and with what stands behind it, and both have to name the same `§` of the same act. Where the words name another act, or the `§` of another text, the citation is refused: `"[skifteloven](https://lovspor.no/lov/arveloven/) § 5"`, `"[Vedtektene § 5](https://lovspor.no/lov/arveloven/)"`, `"[§ 5](https://lovspor.no/lov/arveloven/) første ledd i skifteloven"`, `"skifteloven [§ 5](https://lovspor.no/lov/arveloven/) (arveloven)"`. Other words leave it to the address, and are handed back. An address that has the `§` itself is a whole citation, and any text beside it that has not the name of an act is only handed back: `"[Vedtektene § 5](https://lovspor.no/lov/arveloven/paragraf/5/)"` is § 5 of `arveloven`, with `Vedtektene` in `not_checked`. Words in such a link that speak against the act itself are refused: `"[den gamle loven](https://lovspor.no/lov/arveloven/paragraf/5/)"`, `"[(opphevet)](https://lovspor.no/lov/arveloven/paragraf/5/)"`, `"[forskriften § 5](https://lovspor.no/lov/arveloven/paragraf/5/)"`. Behind a link that is only a `§`, and whose address has none, `i`, `av` or `til` is taken to lead to the text that the `§` belongs to, also behind `første ledd` and the like: `"[§ 5](https://lovspor.no/lov/arveloven/) første ledd i loven"` is refused. With a `§`, a link to another page does not name the act by its address: `"[§ 5](https://example.org/arveloven/)"` is refused.

Of several acts, the one right at the `§` is checked, whether it is written as a slug, a short name or an abbreviation (`"skatteloven § 5-12, jf. opplæringslova"` and `"§ 5-12 første ledd i skatteloven-sktl, jf. aml."` are answered for `skatteloven-sktl`), and the other one is listed in `not_checked`. The act's own date or number beside its name belongs to the name and is not listed (`"skatteloven av 26. mars 1999 nr. 14"`, `"skatteloven (1999)"`). Neither is the whole title that the corpus has for it, whatever that names: `"Forskrift til designloven § 1 (designforskriften)"` is § 1 of `designforskriften`.

Act match is **exact, never fuzzy**. A canonical slug token resolves; so does an act's exact **short name** when it names one act (#585): the kortform without Lovdata's abbreviation (`"skatteloven § 5-12"` resolves to `skatteloven-sktl`) or the abbreviation written with its dot (`"tvl. § 1-1"`). An abbreviation is the one of the act that has it in its short title behind its name (`Arbeidsmiljøloven – aml`): `"aml. § 14-9"` is answered for that act, though the slugs of five regulations under it end in `aml` too, and one that only such titles mention names nothing (`"offanskl. § 5"`). `"mil. strl. § 5"` and `"mil strl. § 5"` are refused, since `milstrl.` is the abbreviation of another act than `strl.` is. If several acts have it (`"grl. § 100"`, the two texts of the Constitution), or if it is a word in the title of another act (`sel`), it means the one that is also named in full: `"selskapsloven (sel.) § 1-1"`. A slug that is a short name of another act too means the other act only right beside a name of that one: `"forvaltningsloven (fvl.) § 1"` and `"forvaltningsloven-fvl (forvaltningsloven) § 1"` are the act of 1967, `"forvaltningsloven § 1, jf. forvaltningsloven-fvl"` is the one of 2025. Each name means the same throughout a citation, with `recorded_at` and without. A kortform of one word must end like the name of an act (`-loven`, `-forskriften`, `-reglementet`, `-instruksen`) or leave off only a number (`tolltariffen` for `tolltariffen-2026`): `REACH`, `brexit` and the genitive `straffelovens` name nothing. In a citation a kortform of several words counts as people write it (`"plan- og bygningsloven § 1-1"`, `"Stortingets forretningsorden § 5"`), unless it holds a preposition. `"se loven § 5"` is no `SE-loven`. A number or a word that ends a sentence is no abbreviation, though a slug may end in it (`"naturmangfoldloven § 17a."`, `"§ 2 om jordbruksvarer."`), unless Lovdata abbreviates an act so (`"fjell."`). The response's `slug` is always the canonical slug it resolved to. A short name several acts carry is refused with them listed (`ambiguous citation: 'satsforskriften' names 7 acts: …; cite the canonical slug`) — but not when it is itself the slug of one of them: `forvaltningsloven` is the slug of the act of 2025, which has not started, and `forvaltningsloven-fvl` that of the act of 1967, which has (#1397). A near miss (`"skattelov"`) never matches: the `reason` then appends an advisory `did you mean skatteloven-sktl?` hint (the same hint appears in `get_law`/`get_section` unknown-slug errors) and AI consumers should confirm via `search_laws`. The same short-name rule applies to the `slug` parameter of `get_law`, `get_section`, `verify_quote` and the other slug-taking tools.

**`valid: true` says that the citation exists, not that the act or the provision has
started.** An answer whose `slug` names an act also carries `act_commencement` when the
manifest holds the source's words. It is about the act as a whole. The table in
[The start of an act](#the-start-of-an-act-act_commencement) tells the questions apart.

**A name that a new act has taken over (#1397).** A new act often carries the name of the
act it will replace. The bare name is its slug from the day it is passed, before it has
started: `forvaltningsloven` is the act of 2025, and `forvaltningsloven-fvl` is the act of
1967. In a citation the bare name means the act that has started, and the answer names the
other act in `act_with_same_name`. From `validate_citation("forvaltningsloven § 13 b")` on
2026-12-24:

```json
{
  "valid": true,
  "slug": "forvaltningsloven-fvl",
  "section_id": "13 b",
  "heading": "§ 13 b. (begrensninger av taushetsplikten ut fra private eller offentlige interesser).",
  "reason": null,
  "act_commencement": {
    "about": {
      "subject": "act_as_a_whole",
      "does_not_determine": [
        "provision_commencement",
        "legal_validity",
        "provision_in_corpus",
        "citation_validity",
        "applicability"
      ]
    },
    "source_text": "1970-01-01",
    "commencement_status": "in_effect",
    "status_reason": null,
    "dates": ["1970-01-01"],
    "evaluation_date": "2026-12-24"
  },
  "act_with_same_name": {
    "slug": "forvaltningsloven",
    "doc_id": "nl-20250620-081",
    "cite_as": "forvaltningsloven av 2025",
    "commencement_status": "not_in_effect",
    "commencement_about": "act_as_a_whole"
  }
}
```

`cite_as` is how a citation names that other act. `citation_hint` of `semantic_search`
names the one that has not started in the same way (`"§ 13 forvaltningsloven av 2025"`).

Two acts share a name only when all of this holds:

- the citation names the slug of an act whose `commencement_status` is `not_in_effect`;
- exactly one act that has started, at least in part, has the same short name;
- the titles of both acts end with that name in brackets, as in "Lov om barn og foreldre
  (barnelova)";
- the two acts are not of the same year.

The citation then means the act that has not started only when it says so. The words beside
the name decide, up to the next `§`; where the name stands more than once, those beside the
first. Of these words the first that belong to one of the two acts count:

- `ny` or `nye` right before the name (the act that has not started);
- the year of an act, also as a part of its id or date, unless a word like `endret` stands
  before it. In `forvaltningsloven av 2025`, right after the name, it counts even then;
- the title of an act from "om" on, if the two titles differ.

Without such words the id of an act, as in `forvaltningsloven § 13 (LOV-2025-06-20-81)`,
says which one is meant: its date does, and the number behind the date is not compared. A year
behind the `§` (`forvaltningsloven § 13 (2025)`), a short date (`20.06.25`) or the number of
the act alone does not.

The answer names the other act in either case. Only a citation that holds the slug of the
older act (`forvaltningsloven-fvl`) or its abbreviation (`inkl.`) is read there and names no
other.

With `recorded_at` nothing is evaluated, so a name is read as the slug it was on that day.
A `slug` parameter is an address and never leads to another act:
`get_section("forvaltningsloven", "13")` serves the act of 2025, and its `act_commencement`
says that this act has not started. The `cross_references` of `get_section` are not read this
way either: where the text of an act says `forvaltningsloven § 13`, `target_slug` is the act
of 2025.

**`recorded_at`** *(optional, ISO `YYYY-MM-DD`, ADR-0011)* — validate against the corpus
state at UTC end-of-day on that date. `valid` then means *"resolved in the corpus state at
that date"* — a statement about what the corpus recorded, never that the citation was
legally in force then. The response also carries `recorded_at` and `corpus_commit`. An act
ingested after the date is `valid: false` in that state — a normal historical negative,
not an error. The cited name is read as of that day: `mapped_from_slug` and
`identity_notice` mean what they mean for `get_section`, on an invalid verdict too.

### `verify_quote(slug, section_id, quote, occurrence=None, recorded_at=None)`

Anti-hallucination guard for verbatim citations. Before answering with text like *"§ 5-12 of Skatteloven says: 'Skattefradraget gis for...'"* call this with the verbatim quote you intend to attribute to that section. Returns `{verified, slug, section_id, reason}`.

- **`slug`** — the act's slug.
- **`section_id`** — the bare numeric id (same form as for `get_section`).
- **`quote`** — the verbatim string to verify against the section: its heading and its text.
- **`occurrence`** — optional, one-based, same convention as `get_section`. Only needed for the handful of acts where one id names more than one `§` (an appendix restarting its numbering, or a genuine upstream repeat) — the same case `semantic_search` flags with `ambiguous_section: true`. A duplicate id **without** an occurrence returns `verified: false` with every candidate occurrence listed in `reason` — re-call with `occurrence=N`. The quote is then checked against that occurrence's text **only**: a quote that actually lives in the other duplicate returns `verified: false`. This is deliberate — the guard never guesses an occurrence and never searches across the candidates, because either would convert ambiguity back into the hallucination it exists to catch. An out-of-range occurrence returns `verified: false` with the valid range.

**Ambiguity recovery flow:** `semantic_search` hit with `ambiguous_section: true` → `verify_quote(slug, section_id, quote)` → `verified: false` with the candidate list in `reason` → pick the occurrence (or read them via `get_section(slug, section_id, occurrence=N)`) → `verify_quote(slug, section_id, quote, occurrence=N)` → deterministic verdict.

**What is compared** is the text a reader sees, heading included. The corpus is Markdown, and its marks are not words of the law: a link counts as its text and not as its target, and emphasis, escapes, note marks (`[^1]`), the marks at the start of a line (`>`, `#`) and the rule line of a table do not count. Before a number, most amounts and a date `>` is no such mark but says "more than" or "after": `> 5 år` is refused where the section says `inntil 5 år`. A quote may also leave out the borders of table cells (`|`) together with the bullets of a list (`-`), with or without the numbers of its items (`1.`), and then everywhere in the quote; a number it does give must be the right one. A cell that repeats the one above it (`〃 …`) may be left out as well, but inside a quote not its mark alone: `Snus Til sammen 500 gram` would make a limit that several rows share one of that row alone. A quote may run over several rows of a table when it begins or ends with a whole row; from inside one row into the next it can put a value beside the wrong words, and is refused with a reason that says so. A row that begins with a repeated cell is whole only with that cell; two or more rows of the same cell may be quoted without it, as the law's page shows them. At the end a row with a single cell is not enough: it is often the heading of the rows below, and the value above it is none of its own. The Markdown as `get_section` returns it is a true quote too, under the same rules.

**Whole words and numbers.** A quote is verified only where it begins and ends with a whole word or number; where its words stand in the section with one of them cut short, `reason` says that. So `skyldig` is refused where the section says only `uskyldig`, `økonomisk virksomhet` for `ikke-økonomisk virksomhet`, `500 kroner` for `1 500 kroner`, `5 prosent` for `2,5 prosent`, `5 °C` for `-5 °C`, `10 prosent` for `5 – 10 prosent`, `100 km` for `100 km/t`, `produkt` for `stoff/produkt`, and a quote that ends with `§ 5` for `§ 5 a`, or with `§ 216` for `§ 216 i` where the next words show that the `i` is a letter and no preposition (`§ 216 i første ledd`).

**A number or a letter alone** (`5`, `§ 5`, `5-12 a`, `2.1`, `(2)`, `b)`, `II`) is not verified, even where it stands in the section: it can be the number of the section or of an item, and says nothing about what it counts. `reason` asks for the words that go with it, `30 dager` instead of `30`. An amount (`1 500`, `2,5`, `2.000`, `5 %`, `5 m`, `-5`), a year and a row of numbers (`180 | 101`) are compared like any other quote.

**Two lines are not one.** A quote may write a line break of the section as a blank, except where that can make another number: for the cells or lines `5` and `100 kroner`, `5 100 kroner` is refused, and for a line that ends with `§ 20` above an item `a.`, so is `§ 20 a`. Nor does the number or the reference at the end of a line go with the words of the next, or the number of an item with the words above it: below a line that ends with `jf. § 44 nr. 3.` the quotes `3. Styret avgjør` and `§ 44 nr. 3. Styret avgjør` are refused, because they read as if that provision said so, and so is `inntil 1.` where `1.` begins the item below (not `… saken. 2.` or `… laget, 2.`, where the line above is closed). A word of its own sentence shows where a reference belongs: `jf. § 44 nr. 3. Styret avgjør` is verified. `reason` asks for the line break or the cell border: with either (`5 | 100 kroner`), the quote is verified.

**What is not judged** is what stands before and after the quote: `gis støtte` is verified in a section that says `skal ikke gis støtte`, so quote the whole sentence. Nor is every cut or every reference recognised: `nr. 3` passes for `nr. 3 e`, `5 %` for `5 % – 10 %`, and `lov om skatt § 5. Styret avgjør` where only `skatteloven § 5. Styret avgjør` would be refused. A letter that can be something else is read one way only: behind a number `a` to `f` belong to its name, so `200 A` alone is refused like `§ 200 a`, and any other letter without the `§` is a unit, so `5 g` alone is an amount, and `13 g. Taushetsplikten` passes where `13 g.` ends the line above. `I` alone is a preposition.

Match is **case-insensitive, whitespace-tolerant, and typography-tolerant**: curly, straight and angle quotes (`«…»`), all dashes and hyphens, `½` and `1/2`, soft hyphens and characters without width are folded before matching (Norwegian legal text is sentence case but AIs sometimes capitalize for emphasis; chat clients rewrite quotes and dashes in transit — an honest quote must not fail over typography). Beyond that, punctuation and accents are NOT normalized — `§` is not the same as `$`, and `§ 5-12` is not the same as `§ 512`.

**Superscripts.** The corpus writes a raised character with a caret (`1 x 10^9`, `m^-2`), in braces where its end would not show (`10^{2/3}`); the square and cube of a unit stay joined (`km2`). A raised figure that ends the line after a number is the mark of a note, `20[^2]`, and is not compared, unless the number is ten or a factor (`10^6`, `2 x 7^2`): then it is an exponent. After a unit or a word it keeps the caret, so in a table `5 g/kg^2` can be the limit 5 g/kg with note 2. A quote may use that notation or real superscripts (`10⁹`, `km²`): both are read the same way. After a digit the raise counts: `109` for 10⁹, or `20²` for the limit 20 with note 2, is another number and is not verified. After a letter it does not: `CO2-utslipp` verifies against `CO^2-utslipp`.

Two texts hold a power without its caret, and there only what they hold is verified. A version read with `recorded_at` from before the corpus was rendered again with renderer 10 says `10-2` for 10⁻². And in a few regulations the source itself has lost the raise in some places, joined (`1 × 109 KDE`) or with a space (`1 × 10 6`), or marks an exponent as a note (`1 av 10[^6]`): the corpus repeats what the source says.

**Table cells that span rows.** Markdown has no such cell. The corpus writes its text in every row it covers, and from the second row on behind a ditto mark: `| Snus | 〃 Til sammen 500 gram |` is the one limit that snus shares with the goods in the rows above it, not a limit of its own. No source document holds the sign `〃` itself. A version read with `recorded_at` from before the corpus was rendered again with renderer 11 has the text in the first row only, and the other values of the rows below it stand too far to the left.

**Sample call:** `verify_quote(slug="skatteloven-sktl", section_id="5-12", quote="Skattefradraget gis for sparing til bolig")`

**Sample output (verified):**

```json
{
  "verified": true,
  "slug": "skatteloven-sktl",
  "section_id": "5-12",
  "reason": null
}
```

**Sample output (not verified — quote not in section):**

```json
{
  "verified": false,
  "slug": "skatteloven-sktl",
  "section_id": "5-12",
  "reason": "quote not found in § 5-12 of 'skatteloven-sktl' after case, whitespace and typographic-punctuation normalization. The quote may be from a different section, paraphrased rather than verbatim, or hallucinated. Call get_section('skatteloven-sktl', '5-12') to read the actual text."
}
```

Catches the most common citation hallucination: AI quotes words that are NOT in the section it cites (often pulled from a different section, paraphrased from memory, or invented). Does NOT catch faithful paraphrases — for those fall back to `get_section` and quote the original Norwegian.

An empty quote, or one without any letter or digit (`.`, `-`), returns `verified=false` with a clear reason. Unknown slug or section returns `verified=false` with the `get_section` error message in `reason` (which already lists available sections).

An answer about a known act also carries `act_commencement` when the manifest holds the
source's words, whether the quote was verified or not. With `recorded_at`, an answer about an
act that is asked for by its slug of today, and had another on that day, carries it only when
the quote was compared with a section. See [The start of an act](#the-start-of-an-act-act_commencement).

**`recorded_at`** *(optional, ISO `YYYY-MM-DD`, ADR-0011)* — verify against the corpus
state at UTC end-of-day on that date. `verified` then means *"this wording appeared in the
corpus text of that section at that date"* — never that it was the law in force then. The
response also carries `recorded_at`, `corpus_commit`, and `xml_hash` only when the
document actually resolved in that state (an unknown slug at that date carries no
`xml_hash`). `identity_notice` (see `get_section`) says when the act checked is not the one
the name means today.

### `get_eu_basis(slug)`

Return the EU / EEA legal basis of a Norwegian act — the list of CELEX identifiers (EU document ids) the act implements. Sourced from Lovdata's `<dd class="eeaReferences">` block at extraction time, normalized to uppercase, deduplicated in source order.

- **`slug`** — the act's kortform (same as for `get_law`).

**Sample call:** `get_eu_basis(slug="personopplysningsloven")`

**Sample output:**

```json
{
  "slug": "personopplysningsloven",
  "doc_id": "lov-2018-06-15-38",
  "title": "Lov om behandling av personopplysninger",
  "dataset": "lover",
  "eu_basis": ["32016R0679"]
}
```

CELEX format: `3<year><type-letter><number>`. Type letter `R` for regulation, `L` for directive, `D` for decision, etc. Examples:

- `32016R0679` — Regulation 2016/679 (GDPR)
- `32014L0090` — Directive 2014/90/EU
- `31993L0013` — Directive 93/13/EEC

`eu_basis` is `[]` (empty list) for acts with no EEA references, or only an `EØS-avtalen` annex link without specific directives / regulations. The tool raises `corpus predates Sprint 8 PR-D` if the manifest record carries `eu_basis: null` (legacy schema) — in that case suggest the user run the `refresh_command` from `corpus_status` to refresh.

**Coverage limit — regulations are effectively absent from this index.** `eu_basis` is
extracted from the `<dd class="eeaReferences">` block of Lovdata's source XML
(`src/lovspor/rendering/document.py:191-215`). Measured on `lovverk 86dc2dabf`
(2026-08-18): **126 of 5,925 documents carry a non-empty `eu_basis`, and all 126 are
`lov`. Not one of the 5,161 `forskrift` records has one** — while 637 forskrifter do cite
EU documents inline in their Markdown, via `](eu/3…)` links that this extractor never
reads.

The practical consequence: `search_eu_implementations("32006R1907")` returns `[]` even
though the corpus contains `reach-forskriften`, whose own first paragraph says the REACH
regulation *gjelder som forskrift* and links it as `](eu/32006r1907)`
(`lovverk forskrifter/reach-forskriften.md:29`) — its manifest `eu_basis` is `[]`. So an empty result means *nothing is recorded*,
not *nothing implements it* — for regulations, read the text with `get_law` rather than
trusting the field. The tool descriptions served to the model say the same.

### `search_eu_implementations(eu_doc_id)`

Reverse-lookup: which Norwegian acts implement a given EU document. Complement to `get_eu_basis` (Norwegian act → EU basis); this one goes EU document → Norwegian acts.

- **`eu_doc_id`** — a CELEX identifier. Case-insensitive (`"32016R0679"` and `"32016r0679"` are equivalent; lovspor stores them uppercase).

**Sample call:** `search_eu_implementations(eu_doc_id="32016R0679")`

**Sample output:**

```json
[
  {
    "slug": "personopplysningsloven",
    "doc_id": "lov-2018-06-15-38",
    "title": "Lov om behandling av personopplysninger",
    "dataset": "lover"
  }
]
```

Sorted by slug for stable output. Empty list when no current act references the given CELEX. Tombstones (removed acts) are excluded — they no longer "implement" anything for current-state queries. Records with `eu_basis: null` (legacy schema, awaiting Sprint 8 backfill) are silently skipped — the result is a partial answer, not an error; the migration will populate them on the next sync.

Use the returned `slug` values with `get_law` or `get_section` to fetch the implementing text.

### `corpus_status(dataset?)`

Return current state of the local corpus plus freshness metadata. Call this proactively when other tools return unexpectedly empty results — a stale corpus (user forgot to `git pull`) is indistinguishable from a missing law from the AI's perspective.

- **`dataset`** *(optional)* — only `lokale-forskrifter`, which adds a `local` block (see [Local regulations](#local-regulations-adr-0016)); any other value is refused with `LocalScopeError`. Omitted, the answer is exactly the central status below, with or without a local dataset in the corpus.

**Sample call:** `corpus_status()`

**Sample output (fresh corpus):**

```json
{
  "manifest_generated_at": "2026-04-27T05:00:00+00:00",
  "manifest_age_days": 0,
  "is_stale": false,
  "schema_compatible": true,
  "total_current_documents": 5910,
  "head_commit": "0c40d0b",
  "head_commit_date": "2026-04-27",
  "head_commit_subject": "migration: generate history for 4522 documents",
  "refresh_command": "git -C /Users/you/lovverk pull",
  "notice": "Corpus is current (0 days old)."
}
```

**Sample output (stale corpus):**

```json
{
  "manifest_generated_at": "2026-04-13T05:00:00+00:00",
  "manifest_age_days": 14,
  "is_stale": true,
  "schema_compatible": true,
  "total_current_documents": 5908,
  "head_commit": "abc1234",
  "head_commit_date": "2026-04-13",
  "head_commit_subject": "sync: 0 new, 5 changed, 0 removed",
  "refresh_command": "git -C /Users/you/lovverk pull",
  "notice": "Corpus manifest is 14 days old. Run: git -C /Users/you/lovverk pull to refresh."
}
```

**Sample output (pre-Sprint-4 schema):**

```json
{
  "manifest_generated_at": "2026-04-26T19:05:00+00:00",
  "manifest_age_days": 1,
  "is_stale": true,
  "schema_compatible": false,
  "total_current_documents": 5910,
  "head_commit": "57c3052",
  "head_commit_date": "2026-04-26",
  "head_commit_subject": "sync: 4522 new, 0 changed, 0 removed",
  "refresh_command": "git -C /Users/you/lovverk pull",
  "notice": "Corpus manifest is on the pre-Sprint-4 schema (5910 of 5910 current documents have no slug field). MCP search/get tools cannot operate on this schema. Run: git -C /Users/you/lovverk pull to refresh."
}
```

`is_stale` flips to `true` when **either**:
- the manifest is more than **7 days old** (one week of skipped syncs), or
- `schema_compatible` is false (manifest pre-dates Sprint 4 — no slug fields on records, every search/get tool returns empty even though the corpus has thousands of files).

The server itself **never** runs `git pull` or fetches from the network — `refresh_command` is a copy-pasteable command for the user to run manually.

### `search_laws(query, dataset?, limit?, authority?)`

Search the corpus for laws whose slug or title contains `query` (case-insensitive substring match against manifest metadata only — no body-text scan).

- **`query`** — substring to match. Empty / whitespace-only queries return `[]`.
- **`dataset`** *(optional)* — `lover` or `forskrifter` (or the full Lovdata key) to filter; `lokale-forskrifter` for the local regulations only.
- **`limit`** *(optional)* — max results (default 20, capped).
- **`authority`** *(optional)* — an SSB KLASS code (4 digits kommune, 2 fylkeskommune), valid only with `dataset="lokale-forskrifter"`: only that authority's regulations. With any other `dataset` it is refused (`LocalScopeError`), as is a value that cannot be a KLASS code.

**Sample call:** `search_laws("jernbane", dataset="forskrifter")`

**Sample output:**

```json
[
  {
    "slug": "forskrift-om-trafikkstyring-og-ruteplanlegging-pa-det-nasjonale-jernbanenettet",
    "doc_id": "sf-20120322-298",
    "title": "Forskrift om trafikkstyring og ruteplanlegging på det nasjonale jernbanenettet",
    "dataset": "forskrifter",
    "last_changed": "2024-08-15",
    "total_changes": 4
  },
  ...
]
```

Use `get_law(slug)` to fetch the full text of any result.

Each hit also carries `commencement_status` and `commencement_about` when the manifest holds
the source's words. They speak of the act as a whole. See [The start of an
act](#the-start-of-an-act-act_commencement).

With `dataset="lokale-forskrifter"` the search covers **only** the local regulations — see below.

---

### Local regulations (ADR-0016)

Regulations enacted by a kommune or fylkeskommune and promoted from the local-law observatory live in `lovverk/lokale-forskrifter/`, a dataset of their own with its own `manifest.json`. They are served **opt-in**: no existing call changes, and nothing local appears unless it is asked for.

- **Addressing.** `<authority_id>/<slug>` — the SSB KLASS code of the authority, then the slug — or the document id (`lk-<authority_id>-<12 hex>`, or `lf-yyyymmdd-nnnn` when the text carries a Lovtidend number). A bare slug never resolves to a local regulation, even when no central law has that slug.
- **`search_laws(query, dataset="lokale-forskrifter", authority?)`** — matches the qualified slug and the title of the current local regulations, and only those; `authority` (KLASS code) narrows it to one authority. Each hit: `slug` (the qualified address), `doc_id`, `title`, `dataset`, `authority_id`, `version`, `observation`.
- **`corpus_status(dataset="lokale-forskrifter")`** — the central status plus `local`: `dataset`, `manifest_generated_at`, `current_documents`, `removed_documents` (withdrawn), `authorities` (per KLASS code, sorted: `authority_id`, `authority_type`, `current`, `removed`), `asserted: false` and a coverage `notice`. There is no hold count: artifacts held before promotion are counted on the archive by the promotion run report, and the corpus never sees them.
- **`get_law(address)`** — the rendered Markdown (front matter with `basis: "observed"`, `asserted: false`, `source_license: "åndsverkloven § 14"`), followed by an **Observation** block holding the label below as JSON. No temporal notice is composed: no valid-time fact is evaluated for local text.
- **`get_section(address, section_id, occurrence?, recorded_at?)`** — the usual section shape plus `doc_id`, `dataset` and `observation`, and without `temporal_notice`. Cross-references are validated against the local document itself and the central corpus. With `recorded_at` the document is read from the corpus state at UTC end-of-day on that date, exactly as for a central act (ADR-0011): the local manifest, the document and its `observations/<slug>.json` come from that commit, the response adds `recorded_at`, `corpus_commit` and `content_hash` (there is no `xml_hash`: there is no XML), and cross-references are validated against that state. A regulation promoted after the date is a plain not-found *in that state* (issue #569 fixed the S5 refusal).
- **`get_observation_history(document, observed_at?, include_text=false)`** — local regulations only (a central slug is refused with `LocalScopeError`; its history is `get_law_history`). Returns `document`, `doc_id`, `dataset`, `versions` (oldest first: `version`, `content_hash`, `observed_at_first`, `observed_at_last`, `observation_count`, `primary_url`, `corroborating_urls`), `source_status`, `excluded` (observations left out of the comparison, such as a tombstoned capture), `observation` and `at`. With `observed_at` — an instant with an offset, e.g. `2026-09-01T12:00:00Z`; a bare date is refused (`ObservedAtError`) because it could fall on either side of a version change — `at` is one typed outcome (`null` without it):

  | `outcome` | when | carries |
  |---|---|---|
  | `contained` | inside a version's closed interval `[observed_at_first, observed_at_last]` | `version`; `text` (that version's Markdown) when `include_text=true`, else `null` |
  | `between_observations` | after one version's last and before the next version's first observation | `before`, `after` — both neighbours, neither asserted at that instant |
  | `before_first_observation` | before the document's first observation | `observed_at_first`, `observation_floor` (`2026-08-19`, the observatory's first capture) |
  | `after_last_observation` | after the last observation (the last interval is closed, not open-ended) | `last`, `observed_at_last` — the version last seen, not asserted past it |

  `observed_at` is the **observation axis** only (when the authority's website was read, ADR-0010) and never selects a corpus state; `recorded_at` is the **transaction axis** (git) and never reads an observation interval. No tool takes both, and an axis sent to a tool that does not take it is refused, not ignored (see [Tools](#tools)). `include_text` needs `observed_at`; an older version's text is read from the checkout's git history, so a shallow clone may not reach it (`LocalCorpusError`).

Every response carrying local content carries this label; `asserted` is always `false`:

```json
"observation": {
  "basis": "observed", "asserted": false,
  "authority": {"id": "3118", "type": "kommune", "name": "Indre Østfold"},
  "source_url": "https://…",
  "observed_at_first": "2026-08-24T11:05:06.922416Z",
  "observed_at_last": "2026-08-24T11:05:06.922416Z",
  "notice": "Observert på myndighetens nettsted; ikke kontrollert mot Norsk Lovtidend eller Lovdata. Lovspor hevder ikke at forskriften gjelder. / Observed on the authority's website; not verified against Norsk Lovtidend or Lovdata. Lovspor does not assert that this regulation is in force."
}
```

`observed_at_first` is the first observation of the served version (front matter); `observed_at_last` comes from `observations/<slug>.json` and is refreshed by the corpus at most weekly. Between observations nothing is asserted. When the served version's front matter states a validity (#639: `status: "repealed"` and `ikraft_end`, written only when the source says so), the label repeats them right before `notice` — on `get_law`, on a `get_section` answer and on a `search_laws` hit alike, so a section or a hit from a repealed regulation says so even though its front matter is not returned. A version stating no validity has neither key: absence is not a claim that the regulation is in force (#646). A listed document whose files are missing or disagree with the manifest is an error (`LocalCorpusError`), never served unlabelled.

Not yet served for local regulations (later ADR-0016 slices): `list_sections`, `verify_quote`, `validate_citation`, `search_body`, `list_recent_changes`, `semantic_search`, the version tools, and `recorded_at` on any tool but `get_section`.

### Forarbeider (#1311)

Published forarbeider (preparatory works) are a separate dataset with three tools of their own (`src/lovspor/mcp_forarbeider.py`). They read only the files `lovspor ops forarbeider-publish` writes, `forarbeider/documents/<document_id>.md` in the lovverk checkout ([decisions §22](decisions.md)); no other tool reads them, and no other tool's answer changes. A forarbeid is preparatory material, **not enacted law**, published on the basis of åndsverkloven § 14 with no licence asserted — never NLOD. Every response carries `dataset: "forarbeider"`, `basis: "åndsverkloven § 14"` and a `notice` saying so.

**Families (#1373).** The engine supports two families, told apart by `document_type`:

| `document_type` | Family | Source |
|---|---|---|
| `prop-l` | Prop. L, government law proposal | regjeringen.no |
| `prop-ls` | Prop. LS, government law and resolution proposal | regjeringen.no |
| `otprp` | Ot.prp., the pre-2009 government law proposal | regjeringen.no |
| `innst-l` | Innst. L, a Storting committee's recommendation on a law proposal (sessions 2016–17 onward) | data.stortinget.no (the XML API only) |

Supported is not published: which documents are in the corpus is what `list_forarbeider` and the status page's coverage (per `document_type`, [corpus coverage](corpus-coverage.md)) show.

**Innst. L answers (#1373, D10 Innst. L C2, C4, C4a, C5; `src/lovspor/mcp_forarbeider_innst.py`).** A row, a search hit and a `get_forarbeider` answer about an `innst-l` document open with `status_notice`, the notice every Innst. L file opens with («Dette dokumentet er en innstilling fra en stortingskomité, ikke vedtatt lov. …»), before `historical_label`; with a `part`, the `body` opens with the notice, then the label if there is one. They also state, as fields of their own rather than under `labels`:
- `adoption`: `state` (`vedtatt`, `delvis vedtatt`, `ikke fulgt` or `ikke fastslått`) as the publication read it from the Storting's votes and typed Lovvedtak reference, never from the case status, with the `vote_ids` and `references` it rests on. Only `ikke fulgt` carries the label «Innstillingen ble ikke fulgt av Stortinget»;
- `source_terms`: the terms of the data.stortinget.no API (NLOD, "Kilde: Stortinget"). They are the licence of the source, kept apart from the basis: `basis` stays åndsverkloven § 14 and `source_license` stays null;
- `stortinget_page_url`: the Innst.'s page on www.stortinget.no as the case's typed reference gives it (`https:` added to a scheme-relative link), or null; never built from the id;
- `parliamentary_case`, `committee`, `proposals` (by citation and URL as the Storting gives them, never fetched), `law_decisions` and `amended_acts` (candidates read from the Lovvedtak text).

The committee speaks in fractions: a remark of "Komiteens flertall, medlemmene fra …" or of a minority is that fraction's view, not the committee's or the Storting's, and the text renders the speaker words as the source writes them. **Snippets (C4a):** the published Markdown does not mark where speaker words end, so an Innst. L snippet that does not start at its paragraph's start is shown with the paragraph's first 600 characters as published: when the match window starts within them, the snippet starts at the paragraph's start; otherwise it is the opening, ` … `, then the window. 600 characters cover the longest speaker words in the fixtures (a whole committee by name, 524). No speaker is inferred or resolved: a back-reference ("Flertallet") is shown as written, and a remark whose speaker words are in an earlier paragraph shows only its own paragraph's opening.

**Verified quotations (#1391).** A quotation the publication proved against its source carries its proof in the front matter's `quotations` list, served under `labels` in every answer. Rule `verified-quotation/1` proves the wording in force on the signature date (lovverk); rule `verified-quotation/2` (variant D, owner decisions 2026-12-22) proves only that the wording is what one announcement in Norsk Lovtidend avd. I (2001–2025) printed (`kind: statute_announcement`, `valid_on: null`, `in_force_claim: false`, attribution Norsk Lovtidend avd. I / Lovdata / NLOD 2.0 for its identifiers and digests). Such a quotation is followed in the body by one italic line, its label: «Sitatets ordlyd er verifisert mot lovteksten kunngjort i Norsk Lovtidend (<lov>). Det er ikke verifisert at denne ordlyden var gjeldende på tidspunktet for innstillingen.», `<lov>` the announcement's citation ("lov 19. juni 2009 nr. 100"). The whole `body` and a `part`'s body holding the quotation hold the line; a search `snippet` that falls in the quotation ends with a blank line and the label. A file whose label lines are not exactly those its rule-2 proofs give is not served. No tool, parameter or description changed.

**Status label (#1363).** Every document row, every search hit and every `get_forarbeider` answer states `historical_label`, ahead of the title and the text: the label the document is published with, or null. There are four: "Historisk dokument: Forarbeid til endringer i en lov som senere er opphevet (…)." (the amended act was later repealed), "Historisk dokument: Forarbeid til en lov som senere er opphevet (…)." (the new act was later repealed), "Forslaget ble ikke vedtatt" (the proposal was not adopted, or was withdrawn) and, for an Innst. L only, "Innstillingen ble ikke fulgt av Stortinget" (adoption state `ikke fulgt`). With a `part`, the `body` opens with the label too. The `notice` and the tool descriptions ask the client to repeat it; the server cannot make a model do so. Null means that no label is published, not that the act is in force.

- **`list_forarbeider()`** — `documents`, one row per published file in id order: `document_id`, `title`, `document_type` (`prop-l`, `prop-ls`, `otprp` or `innst-l`, see the table above), `session`, `proposition_number` (the Prop.'s or the Innst.'s number), `version_id`, `source_url` (the regjeringen.no page, or for an Innst. L the data.stortinget.no API URL), an Innst. L's own fields (above), and `labels`: every further front matter field passed through as published (for instance the repealed act the label names). The published front matter carries no date, so none is listed.
- **`get_forarbeider(document_id, part?)`** — the listing fields, `front_matter` (the file's front matter as published, including `source_url`, `source_sha256s`, `manifest_sha256`, `decision_sha256`, `d10_record_sha256`, the D10 assessment digest (`d10_assessment_sha256` or `d10_assessment_text_sha256`), the policy, `engine_version`, `publication_path`), `parts` (`part`, `source_url`, `heading`: one per source page of a Prop., one per chapter of an Innst. L, in document order) and `body` — the whole Markdown after the front matter, or with `part` (one-based) that part alone. An unknown id is a `ForarbeiderCorpusError` naming the published ids; a malformed id or a part out of range is a `ForarbeiderRequestError`.
- **`search_forarbeider(query, limit=20)`** — case-insensitive substring match over the body text as the source wrote it (Markdown escapes are not matched). `results` (the listing fields, `match_count`, the `part` and `source_url` of the first match, `snippet`; an Innst. L snippet by the rule above), most matches first; `limit` is 0–100.

A file is served only when its front matter states `basis: "åndsverkloven § 14"`, `source_license: null`, `normative: false`, the source, manifest, decision and D10 record digests, one D10 assessment digest under either name, and a `document_id` equal to its file name, and, when a `historical_…` field marks it, one of the status labels in its text. An `innst-l` file must also open with the Innst. L notice before its first part, carry readable `adoption` and `source_terms` fields, carry «Innstillingen ble ikke fulgt av Stortinget» exactly when its adoption state is `ikke fulgt`, and carry an origin label exactly for each announcement its `verified-quotation/2` proofs name; that label on any other document type is refused too. Any other file is not served: `list_forarbeider` and `search_forarbeider` name it under `unreadable` with the reason and still return every other document, and `get_forarbeider` refuses it. A checkout without `forarbeider/` (nothing published yet) is an empty dataset, not an error. The hosted server needs nothing beyond the folder in its checkout.

---

## Discovery flow

A typical AI-assistant interaction with this server follows the same pattern:

1. **`search_laws("topic")`** — find candidates by slug + title metadata. Fast, manifest-only.
2. **`search_body("topic")`** — when the topic doesn't appear in any title (e.g., concepts like *"kryptovaluta"*), scan the body text by substring.
3. **`semantic_search("question phrased naturally")`** — when the user's wording differs from the law's vocabulary (e.g. *"renter rights"* vs *manglende vedlikehold*), substring search misses but cosine-similarity over per-section embeddings finds the right section. Always follow up with `get_section` before quoting — score is similarity, not relevance proof.
4. **`get_law(slug)`** — pull the full text of the chosen candidate.
5. **`get_section(slug, "N-M")`** — when the user wants ONE paragraph, not the whole act. Surgical, cheaper on context window. Returns the section body plus `cross_references` (every section it refers to, already looked up) so the AI sees broken refs inline. Read `act_commencement` before presenting the text as current law: the act may not have started.
6. **`get_law_history(slug)`** — if the assistant needs to reason about *when the corpus recorded changes* to the law (e.g., "when did the corpus's text of § 5-12 last change?"), it pulls the history and inspects events. History events are corpus-recording dates, not entry-into-force dates (ADR-0002).
7. **`list_recent_changes(...)`** — for "what's new in the corpus" queries that don't start from a specific law.
8. **`validate_citation(citation)`** — pre-quote guard. Before quoting a citation in a final answer ("per § 5-12 of Skatteloven..."), call this to confirm both the act and the section actually exist in the corpus. Returns a `valid` bool plus a human-readable `reason` field the AI can quote; words of the citation that were not looked up come back in `not_checked`.
9. **`verify_quote(slug, section_id, quote)`** — anti-hallucination final check. After writing a verbatim quote attributed to a section, call this to confirm the quote actually appears in that section. Catches the most common citation hallucination (AI quotes words that are not in the cited section).
10. **`get_eu_basis(slug)`** — when the user asks about a Norwegian act's EU origin ("does Personopplysningsloven implement GDPR?"), pull the list of CELEX identifiers the act implements.
11. **`search_eu_implementations(eu_doc_id)`** — reverse direction: when the user asks which Norwegian laws implement a given EU document ("which Norwegian laws implement GDPR?"), use the CELEX as the lookup key.
12. **`corpus_status()`** — sanity check. AI assistants should call this when the other tools return unexpectedly empty results, or when the user explicitly asks "is my corpus current?". The `notice` field is human-readable; the `refresh_command` is a copy-pasteable git command the user can run to update.

The twenty-one tools compose: an assistant can stitch together a research workflow without ever needing direct filesystem or git access to `lovverk`. Sprint 9's anti-hallucination layer (`semantic_search` + `cross_references` field on `get_section` + `verify_quote` + `validate_citation`) is designed to make the *fuzzy* retrieval path safe — score-based similarity hits are always followed by verbatim-text reads and verbatim-quote checks before the AI quotes anything. The time-machine tools (`get_law_at`, `list_law_versions`, `diff_law_versions`) extend the same surface to corpus-history research: the AI can answer "what did this corpus hold for Skatteloven on 2026-05-01?" — or "how did the corpus record of Skatteloven change since then?" via `diff_law_versions` — by walking the corpus's git history without any extra plumbing. Per ADR-0002, these answers describe corpus states at UTC dates, never which provisions were legally in force. `get_temporal_events` adds the temporal-events layer on the same surface: what the source *states* about amendments and commencements — at the current state or a historical one — with an explicit, horizon-bounded evaluation date kept strictly separate from the state-selection date (ADR-0012).

---

## Running from a local checkout

The server also runs from a clone of this repo instead of the PyPI release — the path to use for contributing, or whenever you want unreleased changes. Add `"--corpus-path", "/absolute/path/to/lovverk"` only to override the default `fetch-corpus` cache:

```jsonc
{
  "mcpServers": {
    "lovverk": {
      "command": "uv",
      "args": ["run", "--project", "/path/to/lovspor",
               "lovspor", "mcp",
               "--corpus-path", "/path/to/lovverk"]
    }
  }
}
```

---

## Limitations

- **Current laws only, with git-history point-in-time.** The corpus mirrors `gjeldende-lover` and `gjeldende-sentrale-forskrifter` — current laws and central regulations (no repealed acts). They include acts that have been passed and have not started: `act_commencement` says which. The time-machine tools (`get_law_at`, `list_law_versions`, `diff_law_versions`) reconstruct an act's text as of a past date, but only back to the **earliest corpus revision** — a law's text as of 2018-06-01 predates lovspor's tracking window and is not retrievable. Results are corpus states, not legal-applicability determinations, and the `date_in_force` frontmatter field is descriptive metadata only — it is not used to reconstruct validity history (ADR-0002).
- **Local regulations are partial, observed and opt-in.** Only regulations promoted from the observatory are present (one kommune at first), reachable only by a qualified address or `dataset="lokale-forskrifter"`, and labelled observed-not-asserted. A local regulation absent here may well exist. See [Local regulations](#local-regulations-adr-0016).
- **Forarbeider are what has been published, nothing more.** The forarbeider tools serve only documents published through `lovspor ops forarbeider-publish`; an empty result never means no forarbeid exists. They are not enacted law. See [Forarbeider](#forarbeider-1311).
- **`search_laws` matches metadata only.** A law mentioning "klima" in its body but not its title or slug will not be found via `search_laws("klima")` — use `search_body` for that. (The two tools are complementary; `search_laws` is fast, `search_body` is thorough.)
- **No Stortinget enrichment.** Parliamentary metadata (saker, voteringer, publikasjoner) is not surfaced. See [`docs/decisions.md` §3](decisions.md) for the rationale.
- **Limited body-level analytics.** `search_body` finds substrings; `semantic_search` (Sprint 9) finds section-level cosine matches; `get_section` retrieves one `§ N-M` and lists its internal cross-references. Cross-act analytics that go beyond per-section retrieval — e.g. "find every act citing Skatteloven", topic clustering across the whole corpus — are not in scope and would need a richer index than the current per-doc binary embedding files.
- **No paraphrase verification.** `verify_quote` confirms a verbatim string appears in a section; it does NOT verify that a paraphrase faithfully captures legal meaning. For semantic faithfulness the AI consumer must ground in `get_section` and quote the original Norwegian text directly.
- **`get_section` finds the act of a `§` by a link or a canonical slug only.** A link is checked where it points, but a `§` whose act is named directly beside it by title only (*"i lov om X"* without a link or a canonical slug) is not looked up, and one whose act is named further away falls back to the current act in the `cross_references` list and may false-positive validate there. `validate_citation` is the off-ramp for ambiguous cases.
- **A removed law keeps its history, but nothing else.** A tombstoned document (manifest `status: "removed"`) keeps its `history/<slug>.json` — that file is the audit trail that the act existed and was removed, and `lovverk` keeps it deliberately (`lovverk` README, *Repository contents*: "History files for repealed documents are deliberately kept"). What it no longer has is Markdown: the rendered text is deleted (checked 2026-08-18 against `lovverk 86dc2dabf` — none of the 47 tombstones has the file named by its `markdown_path`), so a tombstone is not a current, searchable legal document and its text cannot be served. The original commits are in `lovverk`'s git log either way.
- **Corpus freshness depends on the user.** The server reads whatever is in your local `lovverk` clone. If you don't `git pull`, you'll get stale data. The `corpus_status()` tool flags this (`is_stale: true` past 7 days) and gives the AI a `refresh_command` to suggest, but the server itself never pulls — that's an explicit user action.
- **Body-text search uses substring matching, not BM25 / stemming.** Sprint 8 PR-A added `search_body` which scans full body text — a law mentioning "klima" only in its body IS findable via `search_body("klima")`. But matching is case-insensitive substring only: `search_body("skattefradrag")` will not find docs that only say "skattefradraget" (no stemming). Word-based / stemmed indexing is a follow-up if real use shows it matters.

---

## Troubleshooting

### "no current law with slug ..." or "every search returns []"

The slug doesn't exist in the manifest, or the manifest itself is too old to know about it. Common causes:

- **Stale local clone.** The most common cause. Ask the AI to *"call corpus_status() and tell me if my corpus is current"* — if `is_stale: true` (or `head_commit_date` is many days old), run the suggested `refresh_command` (`git -C /path/to/lovverk pull`) and start a fresh MCP session.
- The slug includes a Lovdata short-form abbreviation (e.g. Skatteloven is `skatteloven-sktl`, not `skatteloven`). Use `search_laws` to find the exact slug.
- The law was removed upstream — only `current` records are retrievable via `get_law`. `get_law_history` would also return "no current law" in this MVP (tombstone history is not exposed).
- Typo / case mismatch — slugs are always lowercase, hyphenated, with Norwegian Unicode preserved (`opplæringslova`, not `opplaeringslova`).

### "manifest references X but file is missing"

Corpus drift: the manifest knows about a file that isn't on disk. Run `git pull` in your `lovverk` clone — the file likely arrived in a commit you haven't pulled yet.

### "history file missing for ..., corpus may predate the Sprint 5 history layer"

The `history/<slug>.json` file isn't present. If your corpus predates the Sprint 5 history migration commit `0c40d0bf` (2026-04-27), refresh it — re-run `lovspor fetch-corpus` (or `git pull` a manual clone).

### "corpus path does not exist" / "is missing manifest.json"

The corpus (the `fetch-corpus` cache at `~/.cache/lovverk`, or a `--corpus-path` you passed) has no `manifest.json`. Run `lovspor fetch-corpus` to populate the default cache, or verify a custom path with `ls /path/to/lovverk/manifest.json`.

### "path X escapes corpus root"

Defensive error. Should not happen with a clean `lovverk` clone — the manifest is sanitized before commit. If you see this with the official `lovverk`, please open an issue. If you see it with a forked or hand-edited corpus, your manifest contains a `markdown_path` or `slug` that resolves outside the corpus root.

### Server doesn't appear in the client's MCP list

- Check the client's MCP logs (Claude Desktop: `~/Library/Logs/Claude/mcp*.log` on macOS).
- Verify `uv` is on your `PATH` — MCP clients often launch in a minimal shell environment without your full `PATH`.
- Try the command standalone: `uvx lovspor mcp` should start and wait for stdio input (append `--corpus-path /path/to/lovverk` if you use a custom clone).

---

## Legal & attribution

The legal text served by this MCP comes from [Lovdata](https://lovdata.no)'s public-data API and is licensed under [NLOD 2.0](https://data.norge.no/nlod/no/2.0/). Every rendered Markdown carries the attribution in its YAML front matter (`source_provider: Lovdata`, `source_license: NLOD 2.0`).

The `lovspor` engine code (this repo) is licensed **AGPL-3.0** (`LICENSE`); versions up to and including commit `632dae8` were MIT. The `lovverk` corpus structure is CC0; the legal text within it remains under NLOD 2.0.

This project follows the conservative legal stance documented in [`docs/decisions.md` §4](decisions.md): only the Markdown derivative is published, never Lovdata's raw XML.

Local regulations (`lokale-forskrifter/`) are not Lovdata data and carry no NLOD: they are published on the basis of åndsverkloven § 14 (`source_license: "åndsverkloven § 14"`), observed on the authority's own website and labelled `asserted: false` (ADR-0016).

---

## Reporting issues

File issues at [github.com/bartoszkobylinski/lovspor/issues](https://github.com/bartoszkobylinski/lovspor/issues). For bugs in the corpus content (rendered text, missing acts), file at [github.com/bartoszkobylinski/lovverk/issues](https://github.com/bartoszkobylinski/lovverk/issues) instead.
