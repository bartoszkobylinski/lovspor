# Deploy: lovspor hosted MCP on a DigitalOcean droplet

The named blocker for the hosted MCP is **TLS** (the transport is plaintext, so a
bearer token on an open port is cleartext on the wire). This recipe terminates TLS
in **Caddy** in front of the localhost-bound app — matching the documented
"TLS terminated upstream" design — and Caddy obtains + renews the Let's Encrypt
certificate automatically.

```
Internet ──HTTPS/443──▶ Caddy (auto Let's Encrypt) ──HTTP──▶ 127.0.0.1:8000
                         TLS terminates here            lovspor mcp-http
                                                        (bearer auth + quotas)
```

## Why a 2 GB droplet

Measured on the real corpus (85,426 sections × 3072-dim int8 embeddings):
**~672 MB steady-state, ~1.24 GB peak during startup warm.** The **$12 / 2 GB**
plan fits both with headroom; 1 GB dies on the warm peak. See the memory cap in
`lovspor-mcp.service`. Re-measure with `deploy/digitalocean/../../` tooling if the
corpus grows a lot (linear in section count) — that's your cue to move to 4 GB.

---

## 1. Create the droplet (your account, your card — this step is yours)

**Console:** Create → Droplet → Ubuntu 24.04 (LTS) → **Basic / Regular / $12 (2 GB /
1 vCPU / 50 GB)** → region **`fra1`** (Frankfurt, EU) → add your SSH key → Create.

**Or `doctl`** (after `doctl auth init` with your token):

```bash
doctl compute ssh-key list            # copy your key's fingerprint
doctl compute droplet create lovspor-mcp \
  --region fra1 \
  --image ubuntu-24-04-x64 \
  --size s-1vcpu-2gb \
  --ssh-keys <YOUR_SSH_KEY_FINGERPRINT> \
  --wait
doctl compute droplet get lovspor-mcp --format PublicIPv4 --no-header   # note the IP
```

## 2. Provision the box

Copy the bootstrap up and run it. It runs in **two passes** because the lovspor
repo is private (`provision.sh` is self-contained — it doesn't need the repo
cloned to start). It is re-runnable on a box it provisioned, and **refuses** one
that is already serving from the pre-envelope layout — see the note under
[First migration](#first-migration-once-on-the-existing-droplet):

```bash
# from your Mac:
scp deploy/digitalocean/provision.sh root@<DROPLET_IP>:/root/
ssh root@<DROPLET_IP> 'bash /root/provision.sh'
```

**Pass 1** installs swap + packages + Caddy + `uv`, creates the `lovspor` user, and
prints a **read-only deploy key**. Add it here:
`https://github.com/bartoszkobylinski/lovspor/settings/keys` (Deploy keys → Add,
read-only). Then run **pass 2** — note the `ssh` one-liner above already returned you
to your Mac, so SSH back in:

```bash
# from your Mac, after adding the deploy key on GitHub:
ssh root@<DROPLET_IP> 'bash /root/provision.sh'   # clones the app, uv sync, fetches
                                                  # the corpus, installs units + Caddyfile
```

Pass 2 also installs `journald-retention.conf` as
`/etc/systemd/journald.conf.d/retention.conf` (`MaxRetentionSec=30day`) and
restarts `systemd-journald`. The lovspor.no privacy page (PR #474) states the
server log is kept at most 30 days, so a rebuilt droplet has to enforce that too.
Caddy's access log is bounded separately, by `roll_size 10MiB` / `roll_keep 5`
in the `log` block of `deploy/digitalocean/Caddyfile`.

## 3. Go live

```bash
# 1. OpenAI key (enables semantic_search; the other 15 tools work without it)
sudo nano /etc/lovspor/lovspor.env          # set OPENAI_API_KEY=sk-...
#    The same file carries the OPTIONAL self-service OAuth pair (commented out by
#    default). Give BOTH a value or NEITHER — one alone and lovspor-mcp exits on
#    start (present-but-empty counts as unset, i.e. opaque-token mode):
#      LOVSPOR_AUTHKIT_DOMAIN=https://your-project.authkit.app
#      LOVSPOR_PUBLIC_URL=https://lovspor.yourdomain.com/mcp   <- must match step 3

# 2. Issue a beta credential — the token prints ONCE, store it now
sudo -u lovspor /opt/lovspor/app/.venv/bin/lovspor tokens issue --label "you@beta"

# 3. Your hostname
echo 'LOVSPOR_DOMAIN=lovspor.yourdomain.com' | sudo tee /etc/default/caddy-lovspor

# 4. DNS: create an A record   lovspor.yourdomain.com -> <DROPLET_IP>
#    (Caddy grabs the cert automatically once this resolves.)

# 5. Start
sudo systemctl restart caddy lovspor-mcp

# 6. Verify
curl -fsS https://lovspor.yourdomain.com/healthz && echo ' OK'
```

## The site is part of the release

Everything Caddy serves outside `/mcp` — the landing page, `/observatory/`,
`/status/`, the connect guides, the EN and PL twins — is built by `lovspor build-site` from the source
checkout and released **together with the corpus** as one envelope (ADR-0014
Decision 6, below). There is no separate site deploy and nothing to rsync: a
site-source change is a release, made live by the same configuration swap as
a corpus update. A box that has not published yet has no site at all: it serves
the placeholder release fragment `provision.sh` writes, a 503 saying so, until
the first envelope is committed — from then on the release's own `site/` tree
is what is served.

Public SSH is firewalled off the droplet by design, so the public IPv4 that
serves the site will time out on port 22. Reach the box over the tailnet
(`root@<DROPLET_TAILSCALE_IP>`), never the public address.

`/observatory/` is not decoration: the crawler's User-Agent advertises that
address to every site it visits, so it has to answer. A site administrator who
finds `lovspor-observatory` in their logs should land on a page telling them
what it does and how to block it.

## Connect a client

```
URL:    https://lovspor.yourdomain.com/mcp
Header: Authorization: Bearer <the token from step 2>
```

If you enabled the OAuth pair in step 1, chat-app connectors (ChatGPT, Claude.ai) can
instead add that same URL and log in through WorkOS — no token to paste. Confirm the
server is advertising it before pointing a connector at it:

```bash
curl -fsS https://lovspor.yourdomain.com/.well-known/oauth-protected-resource/mcp
# 200 + a JSON body naming your AuthKit domain => hosted OAuth is live.
# 404 => the pair is not set; the server is in opaque-token mode (paste-a-token only).
```

The 200 only proves lovspor's half. Connectors also need the WorkOS side set up
(each of these cost a failed login on the hosted instance, 2026-09-30):

- **Dynamic Client Registration enabled** in WorkOS — connectors register themselves.
- **The MCP resource defined and set as the default**, with exactly your
  `LOVSPOR_PUBLIC_URL` (`https://lovspor.yourdomain.com/mcp`). lovspor rejects a JWT
  whose audience is anything else (`src/lovspor/workos_auth.py`); a stale default
  resource shows up in Claude.ai as "Authorization failed" after a successful login.
- **Claude.ai registration choice:** its default, "Use Claude's published identity"
  (CIMD), fails unless CIMD is enabled in WorkOS. With DCR only, pick
  **Register automatically**.

Then, in the client:

- **Claude.ai** — add a custom connector with the `/mcp` URL, **Sign in now**,
  **Register automatically**, and log in on the AuthKit page.
- **ChatGPT** — enable **developer mode**, create a connector with the `/mcp` URL and
  **OAuth** authentication, and log in on the AuthKit page.

Hand-issued `lsp_…` tokens keep working either way — see
[`docs/mcp.md` § Authentication](../../docs/mcp.md#authentication-two-modes).

---

## Operating it

**Deploy an update** (after merging to `main`):

```bash
sudo -u lovspor git -C /opt/lovspor/app pull --ff-only
sudo -u lovspor sh -c 'cd /opt/lovspor/app && /opt/lovspor/.local/bin/uv sync --frozen --no-dev'
sudo -u lovspor sh -c 'cd /opt/lovspor/app && .venv/bin/python scripts/ci/published_sha.py --path droplet --sha "$(git rev-parse HEAD)"' || true
sudo bash /opt/lovspor/app/deploy/digitalocean/sync-units.sh || [ $? -eq 3 ]
sudo systemctl restart lovspor-mcp
sudo journalctl -u lovspor-mcp -n 40 --no-pager
```

The `published_sha.py` line is a shadow check (P0, not enforced). It prints what
CI concluded about the exact commit the box now runs: `PASS`, `FAIL`, `PENDING`,
`MISSING` or `UNKNOWN`, with one state per required check. The deploy goes on
whatever it prints. A verdict other than `PASS` is worth a note in the deploy
log; nothing reads it automatically yet.

`sync-units.sh` installs every systemd unit this checkout ships (the list
`provision.sh` installs too), runs `systemctl daemon-reload`, then compares each
installed unit with the repository copy: one `OK` line per unit, and on any
difference a `DIFF` line per unit and exit `1` — in an `&&` chain that
stops the deploy before the restart. It enables, starts and restarts nothing.
It then asks `lovspor ops alert-target` about `/etc/lovspor/alert.env` — the
alert's own reader, so the verdict cannot drift from what an alert would do —
and prints `alert target: configured` or `alert target: not configured` (never
the URL). Not configured, refused by the reader (`lovspor ops alert --test`
names the reason), or
unknown (the file unreadable — run it as root — or the venv not synced) is exit
`3` with a stderr line naming the file. Exit `3` means the units
are installed and verified but a failed unit would alert no one (#671: 450
site-drift alerts went to an empty `LOVSPOR_ALERT_WEBHOOK` unseen). It is
deliberately **not** a reason to skip the restart — the restart ships the code
just pulled, and a missing webhook is fixed without one — so the deploy line
above tolerates `3` alone (`|| [ $? -eq 3 ]`) while drift (`1`) still stops
the chain; the `not configured` line stays on screen. Set the webhook (see
**Failure alerts**) and the next run exits `0`. To see drift and the alert
target without changing anything:
`sudo bash /opt/lovspor/app/deploy/digitalocean/sync-units.sh --check` (same
exit codes). (#484: the deploy used to leave `/etc/systemd/system` alone, so a
merged unit change never reached the box.)

Restart and release are independent, and neither waits for the other. A release
run before the restart is not refused: it publishes `runtime_tree_match: false`
or `environment_match: false`, which `/status/` shows (the connect guides state
no observation of the service, so they do not change), and the log says **restart
`lovspor-mcp`, then release again**. A restart after a pull without `uv sync` is
`environment_match: false`, and the log says **run `uv sync --frozen --no-dev`,
restart, then release again**. A site-only change needs no restart at all and
moves no comparison. These are advice, not ordered steps.

**Publish a release** (ADR-0014 Decision 6, refining ADR-0013) — corpus and
site as one envelope, made live by one Caddy configuration swap:

```bash
sudo systemctl start lovspor-publish          # HEAD of the corpus clone
sudo journalctl -u lovspor-publish -n 60 --no-pager
```

The unit runs `publish-release.sh`, a thin wrapper over `lovspor release`;
the logic and every crash case live in `src/lovspor/release/`, unit-tested.
In order: `lovspor release live` (root) establishes the **reconciled live
release** — Caddy's running configuration read from its admin socket (R),
the configuration adapted from `/etc/caddy/Caddyfile` with the active
fragment (D) and the marker `/var/www/lovspor-releases/ACTIVE` (M) must name
one release with equal configuration hashes; an unreconciled host, or one
whose admin socket cannot be reached, stops here. `lovspor release build`
(as `lovspor`) runs the release probe (waiting up to 90 s for an MCP still
warming after a restart, #584), computes the candidate's
`release_key` and stops with "already live" when it equals the live
release's; otherwise it builds `corpus/` and `site/` under
`/var/www/lovspor-releases/.build-<random>/`, hard-links unchanged files to
the live release (old mtimes, truthful `ETag`/`Last-Modified`), computes
`release_content_id` over both trees, writes `site-facts.json`'s id,
`release.json` and `release.caddy` (the per-release Caddy fragment), runs the
final `lovspor publish-check` on the temporary directory, and only then
renames it to `/var/www/lovspor-releases/<release_content_id>/` — so nothing
under an id name is ever incomplete. `lovspor release commit <id>` (root)
first refuses a release that would break a URL the live release serves
(`docs/url-contract.md` §4, #820): every page, JSON twin and redirect source
of the live release's `corpus/` must stay live, 301 to a live page, or answer
410. The live release is the reconciled one, and its trees must still hash to
its id. The host is read again before anything moves, under an exclusive lock
on `/var/www/lovspor-releases`. A refusal prints `release refused: …` naming
the URL, exits 1 and changes nothing. Then the commit stages the release's fragment as `/etc/caddy/lovspor-release.caddy.next`,
runs `caddy validate` and `caddy adapt` on the composed configuration,
renames the fragment into place, `systemctl reload caddy`, reads the running
configuration back, and only then writes the marker. A reload failure puts
the previous release's fragment back and exits non-zero; the live release is
untouched throughout. A full release measured 26–44 min end to end on the
2 GB droplet (#1256: I/O- and swap-bound); `lovspor-publish.service` is bounded at 90 min
(`TimeoutStartSec=5400`) and alerts on a timeout like any other failure.

The unit also has `MemoryHigh=800M` (#1261). A release reads far more than it
keeps, and without a limit the kernel makes room for that file cache with the
idle MCP's memory. Above the limit the release is slowed and gives its own cache
back; it is never killed for it. The limit covers the unit only: a
`publish-release.sh` run by hand has none. To take the limit off without a
deploy, until the next reboot:

```bash
sudo systemctl set-property --runtime lovspor-publish.service MemoryHigh=infinity
systemctl show lovspor-publish.service -p MemoryHigh    # MemoryHigh=infinity
```

Rollback is the previous release's own fragment through the same transaction
— the marker's `previous` is kept for exactly this; run it twice to roll
forward. It is the one switch not judged by URL continuity: URLs that only
the release being left introduced answer 404 until a newer release is
committed. A release keeps the fragment it was built with, so rolling back to
one built before the framed 404 page (#662) serves Caddy's empty 404 again
until a newer release is committed:

```bash
sudo /opt/lovspor/app/deploy/digitalocean/publish-release.sh --rollback
```

Publish a specific corpus commit, see what is live, or resolve a state a
crash left (`reconcile` names it — R, D and M — and offers `--complete` or
`--abandon` when there is a choice). A publication run outside the unit has no
`LoadCredential=`, so it names the credential's directory itself; without it
the wrapper refuses before it reads what is live or builds anything (#1262):

```bash
sudo env CREDENTIALS_DIRECTORY=/etc/lovspor/credentials /opt/lovspor/app/deploy/digitalocean/publish-release.sh --ref <sha>
sudo /opt/lovspor/app/deploy/digitalocean/publish-release.sh --reconcile
sudo /opt/lovspor/app/deploy/digitalocean/publish-release.sh --reconcile --complete
sudo /opt/lovspor/app/deploy/digitalocean/publish-release.sh --prune
curl -fsS https://lovspor.no/lov/ | head -c 300
```

A release with any hosted fact `unobserved` is degraded: built without the
credential (`probe_credential_missing`), with an expired or rejected one, or
while the host could not be reached. After the build and before the commit the
wrapper runs `lovspor release observed <id>`, which reads the release's own
`site/site-facts.json`; a degraded release is not committed and the live
release stays. Publishing a degraded release — without the credential, or one
the observation refused — needs a separate, explicit owner decision, and the
run says so with `--allow-degraded` (never read from the environment); the
wrapper logs a warning and goes on. `--migrate`, the first envelope, passes
the same two gates (`--allow-degraded --migrate` for a degraded one):

```bash
sudo /opt/lovspor/app/deploy/digitalocean/publish-release.sh --allow-degraded --ref <sha>
```

`prune` runs only on a reconciled host and never removes the release named
by R, D, the marker's `active` or its `previous`, nor the last fully observed
release (#1262): `<releases>/LAST_OBSERVED` names the release most recently
made live whose hosted facts in `site/site-facts.json` are all observed.
The commit, the reconcile that writes the marker and prune record it, and a
degraded release never replaces it, so degraded releases in a row cannot leave
only degraded releases to go back to. A `LAST_OBSERVED` that cannot be read
stops prune with nothing removed, and no release is recorded until it is
repaired. With no publish running, look at it and remove it, then prune: prune
records the marker's `previous` or `active` again if either is fully observed.
A fully observed release that neither names is no longer protected, so check
`ls` first and keep its id if one is meant to stay:

```bash
sudo cat /var/www/lovspor-releases/LAST_OBSERVED; sudo ls /var/www/lovspor-releases
sudo rm /var/www/lovspor-releases/LAST_OBSERVED
sudo /opt/lovspor/app/deploy/digitalocean/publish-release.sh --prune
``` `--rollback` still goes to the marker's
`previous`; the kept release goes live again through `lovspor release commit
<id>`, judged by URL continuity like any other. The commands read
`LOVSPOR_RELEASES_ROOT`, `LOVSPOR_CADDYFILE`, `LOVSPOR_RELEASE_FRAGMENT` and
`LOVSPOR_CADDY_ADMIN` (`unix//run/caddy/admin.sock`; TCP only during the
migration) — the script exports the droplet's values.

This repository's `deploy/digitalocean/Caddyfile` binds Caddy's admin API to
`unix//run/caddy/admin.sock|0660` and serves everything outside `/mcp` through
`import {$LOVSPOR_RELEASE_FRAGMENT:/etc/caddy/lovspor-release.caddy}`; it names
no release directory and no symlink of its own. Copying it into `/etc/caddy`
by hand on a box that has not migrated fails two ways at once: the import has
nothing to import until a fragment exists, and a `systemctl reload caddy`
through the stock unit line would move the admin endpoint to a socket while
the release commands are still addressing TCP. Putting it in place is the
first migration below. Until a box has been migrated, `lovspor release commit`
refuses there with "does the Caddyfile import the fragment?" and nothing
public changes.

The unit is ordered `After=lovspor-fetch-corpus.service`: a release started
while a fetch runs waits for the fetch, its retries included, to finish
(`systemctl start` blocks until then), so the build never resolves `HEAD` in a
clone mid-switch. A fetch that starts during a release (the hourly timer, or a
retry) runs alongside it
and cannot change what the release publishes: the build has already pinned
`HEAD` to a commit and emits from that commit's objects. No unit lists a
release or a fetch in `Conflicts=` (#545): it is symmetric, so starting either
side would stop the other mid-run. There is no timer yet — publishing is an
operator command until the first releases have shown what a rebuild costs on
this box.

**Corpus refresh** is automatic: `lovspor-fetch-corpus.timer` checks every hour
at minute :27, and the running server picks a new revision up on the next query
(no restart). Force a check now: `sudo systemctl start lovspor-fetch-corpus` (while
a failed run waits for its next attempt, the command waits with it, up to 8 minutes).

A check asks GitHub which revision is published (`git ls-remote`) and compares
the answer with the clone:

- **Nothing new:** it ends there. Nothing is downloaded, no file in the clone is
  written, and the server keeps its caches. The journal says `Corpus unchanged`.
- **Something new:** it fetches the revision, requires that a publication seal
  signed by a pinned key proves it, that it descends from the served one and that
  the deployed engine can read its manifest (`--allowed-signers`,
  `docs/publication-seal.md`), and only then switches the files to it. The journal
  says `Corpus updated`. The first query after a switch rebuilds the server's
  indexes and is slower.
- **Anything wrong before the switch** (GitHub unreachable, no seal, a rewritten
  history): the run fails with one `error:` line, and the server keeps the
  revision it has.

A failed run is started again after 8 minutes, at most 3 starts an hour
(`Restart=on-failure`, `StartLimitBurst=3`, #234). One transient GitHub failure,
or a head published seconds ago whose seal has not landed yet, therefore passes
without an alert. When all three fail, the unit stays `failed` until the next
hour's run. That final failure, and only that one (`RestartMode=direct`), sends a
failure alert (see **Failure alerts** below), so a lasting fault alerts once an
hour. Starts by hand count against the same limit; `sudo systemctl reset-failed
lovspor-fetch-corpus` clears it. Details: `systemctl status lovspor-fetch-corpus`
or `journalctl -u lovspor-fetch-corpus`.

What the `error:` line means:

- `no refs/tags/sync/* tag points at …` or `signature not accepted`: the
  published head carries no seal from a key in the deployed
  `ops/publication-signers`. Look at the `seal` job of the last "Sync legal
  corpus" run. A commit pushed to `lovverk` by hand has no seal either, and the
  nightly sync refuses to start from it (`docs/publication-seal.md`): the server
  stays on the last sealed revision until a sealed one is published. After a key
  rotation, deploy.
- `does not descend from the served one`: published history was rewritten or
  rolled back. Find out why before touching the clone.
- `carries a manifest this engine cannot read`: the corpus needs a newer engine
  than the deployed one (deploy it), or the manifest was published damaged.
- `would be overwritten by merge`, `.lock': File exists` or `exists and is not a
  lovverk clone`: an earlier run was cut short (a reboot or a kill while git was
  writing files), or a first clone was refused. The refresh never writes over such
  a folder by itself. Whichever message came, the index tells the two apart:
  `sudo ls /opt/lovspor/.cache/lovverk/.git/index`.
  - **No such file:** a first clone that was refused or cut short. Never write its
    files out by hand (`git reset`, `git checkout`), because they may be the refused
    revision. Remove the folder and, once the published head is sealed, clone again.
    By hand, because a full clone (~2.2 GB) may take longer than the 10 minutes the
    unit allows:

    ```bash
    sudo -u lovspor sh -c 'cd /opt/lovspor/app && LOVVERK_CORPUS_PATH=/opt/lovspor/.cache/lovverk .venv/bin/lovspor fetch-corpus --full-history --allowed-signers ops/publication-signers'
    ```

  - **The index is there:** a switch was cut short, and the served files may be a
    mix of two revisions. Put the last verified revision back with the commands
    below. The clone holds nothing but published files, so there is nothing of the
    box's own to lose. (The third command does nothing in a clone without an index.)

```bash
sudo systemctl stop lovspor-fetch-corpus                                    # ends a run or a waiting retry
sudo find /opt/lovspor/.cache/lovverk/.git -name '*.lock' -print -delete    # what the killed git held
sudo test -f /opt/lovspor/.cache/lovverk/.git/index && \
  sudo -u lovspor git -C /opt/lovspor/.cache/lovverk reset --hard HEAD && \
  sudo -u lovspor git -C /opt/lovspor/.cache/lovverk clean -f -d            # files it changed, then files it added
sudo systemctl reset-failed lovspor-fetch-corpus
sudo systemctl start lovspor-fetch-corpus; journalctl -u lovspor-fetch-corpus -n 10 --no-pager
```

**Failure alerts** (#478). `lovspor-fetch-corpus`, `lovspor-publish`,
`lovspor-corpus-maintenance` and `lovspor-site-drift` carry `OnFailure=lovspor-alert@%n.service`: when one of them
enters `failed`, systemd starts the template `lovspor-alert@.service`, which runs
`lovspor ops alert --unit <that unit>` as root. It POSTs one short message —
unit, host, UTC time, systemd `Result`, exit status and the last 20 journal lines,
each cut to 240 characters and the whole bounded to 1,800 — to the webhook you
configure. The target is yours: ntfy, Discord, Slack, an e-mail-to-webhook gateway.

- **Where:** `/etc/lovspor/alert.env`, `root:root` mode `0600` (provisioning
  creates it commented out). It is deliberately not `/etc/lovspor/lovspor.env`:
  that file is readable by the MCP service's group, and a webhook URL is a bearer
  secret for most targets. The command reads the file itself — no
  `EnvironmentFile=` — so the URL is never in a process environment, and the MCP
  service does not need or see it. A variable set in the calling process wins
  over the file (handy for a one-off test; prefer the file).
- **`LOVSPOR_ALERT_WEBHOOK`:** the full `http(s)://` URL. Unset, empty or file
  absent: the alert unit logs `alert webhook not configured` and exits 0 —
  never a second failed unit. The gap is reported where an operator looks
  instead: `sync-units.sh`, which every deploy runs, prints `alert target: not
  configured` and exits `3` until the webhook is set (#671). Logs name only
  the scheme and host (`https://ntfy.sh/…`), never the path or credentials.
- **`LOVSPOR_ALERT_FORMAT`:** `text` (default) posts the message as
  `text/plain` with ntfy's `Title`/`Priority: high`/`Tags` headers — right for
  ntfy (`https://ntfy.sh/<topic>`) and any plain-body endpoint. `json` posts
  `{"text", "content", "unit", "host", "time", "result", "exit_status",
  "journal", "test"}` — Slack incoming webhooks read `text`, Discord webhooks
  read `content`, a generic receiver gets the fields.

```bash
# configure (restart nothing: the file is read at every alert)
sudo nano /etc/lovspor/alert.env
#   LOVSPOR_ALERT_WEBHOOK=https://ntfy.sh/<an-unguessable-topic>
#   LOVSPOR_ALERT_FORMAT=text
# send a test alert (reads no unit state; the message starts with [TEST])
sudo /opt/lovspor/app/.venv/bin/lovspor ops alert --unit lovspor-publish.service --test
# prove the real path — the template unit, as OnFailure= starts it (not marked TEST;
# it reports lovspor-publish's current Result, e.g. success)
sudo systemctl start lovspor-alert@lovspor-publish.service.service
sudo journalctl -u 'lovspor-alert@*' -n 20 --no-pager
# the wiring systemd actually loaded
systemctl show -p OnFailure lovspor-fetch-corpus lovspor-publish lovspor-site-drift
```

`lovspor-site-drift` fails hourly while drift lasts (and before the first
release), so it alerts hourly — the same truthful state `systemctl --failed`
shows. It never stops a release and never alerts because one is running
(#545): a check fired at `:17` during a release waits behind it (`After=`), and
its `ExecCondition=` skips the run if `lovspor-publish` is still busy —
`journalctl -u lovspor-site-drift` then shows the condition failing and the unit
goes back to `inactive`, not `failed`. `lovspor-mcp` has no `OnFailure=`: it restarts itself every 5 s
(`Restart=on-failure`), which never reaches `failed` under the default start
limit, so the hook would either never fire or fire on every crash; its
availability is an external probe's job. Exit codes of `lovspor ops alert`: 0
sent or not configured, 1 the configuration or the delivery failed (the reason is
in the alert unit's journal), 2 a malformed `--unit`. `lovspor ops alert-target
[--env-file …]` reads the file only (never the calling shell's variables): 0
configured, 3 not (#671).

**Install the alerts on the existing droplet** (it predates this in
`provision.sh`; do not re-run provisioning there — see First migration). The same
block also brings the droplet's timer units up to the repository (#484): on
2026-09-30 its installed `lovspor-fetch-corpus.service` lacked the #234 retry and
`--full-history`, and the drift pair was not installed at all. As root over the
tailnet, after the PR is merged — safe to run again, every step overwrites with
the repository copy or checks first:

```bash
sudo -u lovspor git -C /opt/lovspor/app pull --ff-only
sudo -u lovspor sh -c 'cd /opt/lovspor/app && /opt/lovspor/.local/bin/uv sync --frozen --no-dev'
sudo bash /opt/lovspor/app/deploy/digitalocean/sync-units.sh || [ $? -eq 3 ]
sudo sh -c 'test -f /etc/lovspor/alert.env || printf "%s\n" "LOVSPOR_ALERT_WEBHOOK=" "LOVSPOR_ALERT_FORMAT=text" > /etc/lovspor/alert.env'
sudo chown root:root /etc/lovspor/alert.env
sudo chmod 600 /etc/lovspor/alert.env
sudo test -s /etc/lovspor/credentials/site-probe && echo "site-probe credential: present" || echo "site-probe credential: MISSING (drift check will fail)"
sudo systemctl enable --now lovspor-fetch-corpus.timer lovspor-site-drift.timer
sudo systemctl restart lovspor-mcp
sudo journalctl -u lovspor-mcp -n 40 --no-pager
systemctl list-timers --all | grep lovspor
systemctl show -p OnFailure lovspor-fetch-corpus lovspor-publish lovspor-site-drift
sudo /opt/lovspor/app/.venv/bin/lovspor ops alert --unit lovspor-publish.service --test
```

The `sync-units.sh` line installs the units, reloads systemd and prints one
`OK` per unit; a `DIFF` means the installed copy is not the repository's, and
the script exits `1`. Its `alert target: not configured` line (exit `3`,
tolerated by that line) stays until the webhook is set. The drift check's first run (the next `:17`) presents
the release probe's credential, `/etc/lovspor/credentials/site-probe` — the
`present` line above; without it every hourly run fails and, with a webhook set,
alerts. The last line prints `alert webhook not configured` until you set
`LOVSPOR_ALERT_WEBHOOK` in `/etc/lovspor/alert.env`; set it, run the line again,
and the `[TEST]` message arrives. The MCP restart is the ordinary deploy's (the
checkout moved), not something the alerts need.

**Corpus maintenance** (#1445). Every publication adds a pack to the corpus clone.
Git would merge them by itself (2.43 above 50 packs, newer versions much sooner), but
a refresh starts that work in the background and systemd kills it when the refresh
unit ends. `lovspor-corpus-maintenance.timer`
does it instead, on Sundays at 02:47 UTC, in the foreground of its own unit:

- It merges packs smaller than 256 MB and never rewrites a larger one, so a run
  reads and writes at most about 500 MB however large the corpus is. No object is
  dropped: history, attestation notes and unreachable commits stay.
- A merged pack is deleted by the *next* run, so a query or a build that has it
  open is not disturbed. Until then it takes its space twice.
- It turns git's own background housekeeping off in this clone (`maintenance.auto`),
  also for a `git fetch` typed by hand. It keeps every fetch as a pack
  (`fetch.unpackLimit`), because nothing packs loose objects any more.
- A refresh or a release started during a run waits for it, 24 minutes at worst:
  the unit's own time limits add up to less. A run that finds one of them busy, or a
  refresh waiting for its retry, is skipped until the next Sunday, without an alert.
- A run that cannot learn their state from systemd does not start, and alerts. A
  `publish-release.sh` or `fetch-corpus` typed by hand is not a unit and is not seen:
  the clone stays correct then, but the two share the processor.
- It gets idle processor time and at most 512 MB of memory. The MCP server needs no
  restart. A run that fails alerts, and the clone stays as usable as it was.

`sync-units.sh` installs the pair but enables nothing. Once, on a box provisioned
before it existed, at a quiet hour:

```bash
sudo systemctl enable --now lovspor-corpus-maintenance.timer
sudo -u lovspor git -C /opt/lovspor/.cache/lovverk count-objects -v     # packs, size-pack (KB); note them
df -h /opt/lovspor                                                      # a run needs about 0.5 GB free
sudo systemctl start lovspor-corpus-maintenance                         # merges; one pack more than before
sudo journalctl -u lovspor-corpus-maintenance -n 20 --no-pager          # "Consumed ... CPU time", memory peak
sudo systemctl start lovspor-corpus-maintenance                         # deletes what the first run merged
sudo -u lovspor git -C /opt/lovspor/.cache/lovverk count-objects -v
```

A clone with more than 256 MB of small packs needs one more run for each further
256 MB; the timer gets there by itself. If a run fails with
`multi-pack-index.lock': File exists`, git was killed while it wrote (a power cut,
the memory limit). With no maintenance running, delete
`/opt/lovspor/.cache/lovverk/.git/objects/pack/multi-pack-index.lock` and start it
again. To undo all of it: disable the timer, then `git config --unset` the two
settings above. The packs and the index stay valid for any git.

**Full git history is required** on this box: the hosted MCP exposes the
time-machine tools, so the fetch units run `fetch-corpus --full-history`
(~2.2 GB total). A shallow checkout would limit `get_law_at` /
`diff_law_versions` to post-provisioning dates (ADR-0003). Deepen a legacy
shallow checkout with: `sudo -u lovspor git -C /opt/lovspor/.cache/lovverk fetch --unshallow`.

**Logs / health:**

```bash
sudo journalctl -u lovspor-mcp -f                 # app
sudo journalctl -u lovspor-mcp --since today -o cat | grep lovspor.metrics | /opt/lovspor/app/.venv/bin/lovspor ops usage   # hourly usage (docs/operations.md)
sudo tail -f /var/log/caddy/lovspor.log           # proxy / TLS
curl -fsS https://lovspor.yourdomain.com/readyz   # corpus present + reader ready
sudo systemctl status lovspor-mcp caddy
sudo curl --unix-socket /run/caddy/admin.sock http://localhost/config/ | head -c 200; echo
```

That last line is Caddy's admin API, and it is the only way to ask what Caddy is
actually serving. Since the migration it answers on a Unix socket owned by the
release group, so it needs `sudo` (or membership of `lovspor-release`) and the
`--unix-socket` flag: **`curl localhost:2019` no longer answers anything**, on
purpose — on that port every process on the box, `User=lovspor` included, could
rewrite the running configuration without touching a file.

**Revoke a credential** — the server re-reads the store live:

```bash
sudo -u lovspor /opt/lovspor/app/.venv/bin/lovspor tokens list
sudo -u lovspor /opt/lovspor/app/.venv/bin/lovspor tokens revoke <id>
```

**Rollback** (emergency, on-box — detached HEAD is expected and temporary):

```bash
sudo -u lovspor git -C /opt/lovspor/app checkout <good-sha>
sudo -u lovspor sh -c 'cd /opt/lovspor/app && /opt/lovspor/.local/bin/uv sync --frozen --no-dev'
sudo bash /opt/lovspor/app/deploy/digitalocean/sync-units.sh || [ $? -eq 3 ]
sudo systemctl restart lovspor-mcp
# return to the tip once the fix is in — leaves a clean, trackable branch for future pulls:
sudo -u lovspor git -C /opt/lovspor/app checkout main
sudo -u lovspor git -C /opt/lovspor/app pull --ff-only
```

The durable fix for a bad release is `git revert` on `main` + redeploy, not a
long-lived detached checkout.

**Log retention (30 days).** The live droplet predates this file in
`provision.sh`: the owner applied `/etc/systemd/journald.conf.d/retention.conf`
by hand on 2026-09-30, because the privacy page (PR #474) promises the server
log is kept at most 30 days. It is byte-identical to
`deploy/digitalocean/journald-retention.conf`. To re-apply it after a change:

```bash
sudo install -D -m 0644 /opt/lovspor/app/deploy/digitalocean/journald-retention.conf /etc/systemd/journald.conf.d/retention.conf
sudo systemctl restart systemd-journald
systemd-analyze cat-config systemd/journald.conf | grep MaxRetentionSec
```

---

## First migration (once, on the existing droplet)

The droplet provisioned before the release envelope existed serves the corpus
through the symlink `/var/www/lovspor-current` and the landing pages from
`/var/www/lovspor`, with Caddy's admin API on the default `localhost:2019`.
Moving it onto the envelope is **one operator-run procedure, once** (ADR-0014
Migration): the ordinary release with one extra step, the new Caddyfile, and one
difference of address — the load that installs the new configuration is the load
that moves the admin endpoint onto the socket, so it can never be `systemctl
reload caddy` (the stock line derives the address from the file it hands over and
would reach nothing). It is `caddy reload --address localhost:2019`, delivered
explicitly to the endpoint that is still running, and its reverse is the previous
Caddyfile delivered explicitly to the socket.

`lovspor release migrate` performs it in the ADR's order — preflight, the
fragment staged, the previous Caddyfile kept as `/etc/caddy/Caddyfile.pre-envelope`,
the new file and the runtime directory installed, `caddy validate`, the reload to
`--address localhost:2019`, verification over the socket, the `ExecReload=` pair
**last** — and records every checkpoint, so a crash is resolved by `reconcile`
rather than by hand.

**Do not run `provision.sh` on the live droplet.** It writes the whole drop-in,
`ExecReload=` pair included, which on a box still answering on TCP points every
`systemctl reload caddy` at a socket that does not exist yet — and it installs
the socket-admin Caddyfile over the live one with no `.pre-envelope` backup, so
the next `systemctl restart caddy` serves the 503 placeholder instead of the
site. That two-phase split is the entire reason the migration is a command and
not a copy.

The script refuses this itself: `/etc/caddy/Caddyfile` present and
`/var/www/lovspor-releases/ACTIVE` absent is a box that has never published
through the envelope, and it exits 1 naming `lovspor release migrate`. The one
legitimate re-run that rule also catches — a box this script provisioned that
has not published yet, e.g. pass 2 interrupted — is
`LOVSPOR_PROVISION_FORCE=1 sudo -E bash provision.sh`.

Reach the box over the tailnet (`root@<DROPLET_TAILSCALE_IP>`); public SSH is
firewalled off. All commands below run as root unless they say otherwise.

Failure alerts (#478) are installed on this box separately, after the
migration: **Operating it → Install the alerts on the existing droplet**.

### 1. Read the box first (changes nothing)

```bash
caddy version
systemctl show caddy -p ExecReload -p User -p Group
curl -fsS localhost:2019/config/ | head -c 200; echo    # TCP answers today
ls -la /run/caddy 2>&1                                  # must not exist yet, or be empty
cat /etc/systemd/system/caddy.service.d/lovspor.conf 2>&1   # absent, or the two lines below
ls -l /etc/systemd/system/caddy.service.d/              # no leftover *.pre-envelope backup
ls -l /etc/caddy/lovspor-release.caddy* 2>&1            # both names must be free (see below)
ls -ld /var/www/lovspor-current /var/www/lovspor; ls /var/www/lovspor-releases/ 2>&1
df -h /var/www
systemctl status lovspor-publish --no-pager | head -5
date -u    # stay clear of minutes :17 (drift timer) and :27 (corpus check)
```

The migration overwrites that drop-in, and its rollback puts back what was at
the name — which is one of three things, recorded under two names beside it
(systemd reads `*.conf` out of a drop-in directory and nothing else, so neither
is visible to the unit):

| What was at `lovspor.conf` | What the migration writes | What the rollback does |
|---|---|---|
| the bytes of a drop-in | `lovspor.conf.pre-envelope`, holding them | writes them back |
| a file with no bytes | `lovspor.conf.pre-envelope`, empty | writes an empty file back |
| nothing | `lovspor.conf.pre-envelope.absent` | removes the drop-in |

An empty file and an absent one are both zero bytes, so the *length* of a backup
can never tell them apart — the name that holds the record does. Exactly one of
the two is written, so `ls -l /etc/systemd/system/caddy.service.d/` after the
cutover tells you which state the box is going back to. The preflight refuses
anything that is neither absent nor exactly

```
[Service]
EnvironmentFile=/etc/default/caddy-lovspor
```

— a symlink at the name included, since that is neither those bytes nor, when
it dangles, absence. So an edited drop-in is a decision for you, not a guess for
the code. The refusal says *move it aside and re-run*; read what that costs
before you take it.

**Moving the drop-in aside makes it absent, and absence is what the rollback
puts back.** Nothing breaks in between — the migration installs its own drop-in,
`EnvironmentFile=` included — but after `--migrate-rollback` or `--rollback
--offline` the name is empty again, `caddy.service` stops reading
`/etc/default/caddy-lovspor`, `{$LOVSPOR_DOMAIN}` is unset, and the next
`systemctl restart caddy` brings Caddy up with no site name. So replace the
drop-in rather than removing it, and keep your copy:

```bash
cp /etc/systemd/system/caddy.service.d/lovspor.conf /root/lovspor.conf.mine
printf '%s\n' '[Service]' 'EnvironmentFile=/etc/default/caddy-lovspor' \
	>/etc/systemd/system/caddy.service.d/lovspor.conf
systemctl daemon-reload
```

Keep `/root/lovspor.conf.mine`: whatever your drop-in added beyond those two
lines, the migration does not carry it forward and no rollback puts it back. If
you do move the drop-in aside instead, restore your copy by hand after any
rollback — the migration will have recorded "there was no drop-in", faithfully.

Both fragment names — `/etc/caddy/lovspor-release.caddy` and its `.next` — must
be free. The migration writes them and keeps no copy of what was there, so it
refuses either one and names what to do: move an unknown file aside; `rm` a
leftover `.next`, which is what a crash between staging and step (a) leaves and
is a file nothing has read. (`--abandon` cannot clear that one: step (a) never
ran, so there is no backup for it to restore.) A box provisioned by the current
`provision.sh` has a placeholder at the first name — but that is an envelope box
already, and the preflight refuses it several ways before this one.

The first envelope has no live release to hard-link against, so its `corpus/`
tree is a full second copy beside the old flat releases until step 8 retires
them — that is what `df -h /var/www` is for.

### 2. Deploy the app and install what provisioning would have

```bash
sudo -u lovspor git -C /opt/lovspor/app pull --ff-only
sudo -u lovspor sh -c 'cd /opt/lovspor/app && /opt/lovspor/.local/bin/uv sync --frozen --no-dev'
sudo -u lovspor git -C /opt/lovspor/app status --porcelain    # must print nothing: a build refuses a dirty tree
sudo install -m644 /opt/lovspor/app/deploy/digitalocean/lovspor-publish.service /etc/systemd/system/
sudo install -d -o lovspor -g lovspor -m 755 /var/www/lovspor-releases
sudo systemctl daemon-reload
```

### 3. Restart the MCP, so the first site describes the process that is running

```bash
sudo systemctl restart lovspor-mcp
sudo journalctl -u lovspor-mcp -n 40 --no-pager
curl -fsS http://127.0.0.1:8000/readyz | head -c 400; echo
```

Not a precondition — a release before the restart publishes
`runtime_tree_match: false` and says so — but doing it first is one fewer
comparison to explain on the first public page.

### 4. The socket's group, the two rehearsals, then the preflight

```bash
sudo groupadd --system --force lovspor-release
sudo usermod -aG lovspor-release root
```

**Rehearse the migration before you run it. The cutover is authorised by BOTH
rehearsals, never by either alone** (ADR-0014 Validation). They cover different
things and neither covers the other's: `rehearse-migration.sh` walks the
address transitions, a load Caddy rejects, the rollback and the admin socket's
four facts on a running second instance, and looks at no URL;
`rehearse-urls.sh` compares what the two configurations *answer*, and starts
nothing. A Caddyfile can pass every one of (g)'s sub-steps and serve 404 on
`/lov/…`.

#### 4a. The second instance (ADR-0014 Validation (g))

The load that installs the new
configuration is the load that moves the admin endpoint onto the socket, and
the way back is a load delivered to that socket — neither can be tried twice on
the box that serves the site. So both are walked first on a *second* Caddy
instance, `caddy-rehearsal.service`, with its own unit, its own loopback port,
its own admin addresses, its own runtime directory, its own drop-in directory
and its own releases root. Nothing it touches is this box's serving
configuration: `lovspor release rehearse` refuses `--unit caddy` and
`--caddyfile /etc/caddy/Caddyfile` by name, before it reads anything.

```bash
df -h /var/www     # the rehearsal builds a full envelope of its own
sudo bash /opt/lovspor/app/deploy/digitalocean/rehearse-migration.sh
```

About five minutes, most of it the build. It prints one line per assertion, in
the ADR's order: (i) the instance on the previous Caddyfile with TCP answering
and no socket; (ii) a load Caddy *rejects*: R must stay the previous
configuration, read over the rejected configuration's socket — Caddy v2.11.4
moves its admin endpoint there anyway and stops TCP, and the step requires
exactly that ordering, so a Caddy that orders it differently fails the step —
then `reconcile --abandon`, the way out step 5 names, which must leave TCP
answering the previous configuration, nothing answering on the socket, no file
at its name and nothing of the attempt behind; then the real cutover with the
socket absent immediately
before the reload and answering immediately after it, TCP refusing, R naming
the envelope and `ExecReload=` naming the explicit socket address; (iii) the
rollback delivered to the socket — preceded by a plain `systemctl reload` of
the previous Caddyfile through the stock line, which **must fail**, because
`caddy reload` derives `localhost:…` from the file it hands over and that is
what makes the rollback's explicit `--address` load-bearing; (iv) the cutover
again and one steady-state `systemctl reload` through the drop-in; (v) two
restarts, each followed by the admin socket's four facts — mode `0660`, the
release group, root can `GET /config/` over it, `lovspor` cannot, nothing on
TCP — and a socket whose mode and group were set once *by hand*, which must
fail those facts after a restart.

Exit 1 names the sub-step that did not hold: **stop, and do not cut over.** The
instance and its whole tree are removed when the script exits, however it
exits; `--keep` leaves it up for inspection, and
`systemctl stop caddy-rehearsal` plus `rm -rf /etc/caddy/rehearsal
/var/www/lovspor-rehearsal /etc/systemd/system/caddy-rehearsal.service*` takes
it down by hand.

**This rehearsal cannot run in CI, and no test result substitutes for it.**
There is no `caddy` binary and no systemd on the runner, so CI proves only that
the Python is sound and that the assertions fire against the fakes
(`tests/unit/test_release_rehearsal.py`, including a test for each negative
fixture proving it really does fail). Whether *this* Caddy build accepts the
`|0660` suffix, whether its adapted JSON hashes equal to what `GET /config/`
returns, and whether a restart really recreates the socket `0660` in the group
are facts only the droplet can report. That is the whole reason this step
exists.

#### 4b. The URL dry-run (ADR-0014 Validation, first-migration rehearsal, staged)

The other half, and the only check in the whole sequence that looks at what the
site serves:

```bash
df -h /var/www     # this one builds an envelope of its own too
sudo bash /opt/lovspor/app/deploy/digitalocean/rehearse-urls.sh
```

It starts nothing. `caddy validate` and `caddy adapt` over `/etc/caddy/Caddyfile`
— the configuration serving right now — and over the new one from the checkout,
against a freshly built envelope and the flat release still behind
`lovspor-current`, and then a route-by-route comparison of the two adapted
configurations. `/var/www` below is the deployment root the script passes as
`--deployment-root`, never the root it builds the envelope under.

The envelope is built from the corpus commit the old configuration is *already
serving* — read off the name of the flat release behind `lovspor-current`,
`<YYYYMMDDTHHMMSSZ>-<sha12>` — and the run announces it in its first lines. That
pin is what makes the comparison possible at all: `staged.corpus` compares the
served file's bytes, so any document the corpus changed since that release
differs on its SHA-256 alone and the assertion refuses — measuring corpus
movement rather than the migration, after an hour and a half of work (#331).
`--ref <sha>` names a different corpus commit; a box whose `lovspor-current` is
absent or points at anything but a release directory is refused by name, never
quietly built against `HEAD`.

While it runs it reports progress on **stderr**: how many URLs it will ask each
configuration, the start of each of its three passes over them (the previous
configuration, the new one, and the previous one again for the rollback), no
more often than every 30 seconds a line with how many of them that pass has
answered, the rate and an ETA, and each assertion as it starts. The ETA is the pass's rate so
far carried forward, not a measurement of this box. The verdict goes to stdout,
once, when the run finishes — one line per assertion:

* `staged.corpus` — every corpus URL the old configuration **answers** gets the
  same response from the new one, served from exactly `<release>/corpus`, and
  every Caddy snippet the new configuration imports from inside `/var/www` lives
  inside the release envelope. "Answers" means the same handler, the same file
  by root-relative name and by SHA-256 of its bytes, the same status and the
  same `Location` — everything but the **root**, which the migration moves on
  purpose. A URL the new configuration answers and the old one does not (the
  ADR-0013 manifest, say) is no obstacle: the comparison is one-directional.
* `staged.proxied` — `/mcp`, the health probes and the OAuth document keep their
  upstream.
* `staged.site` — `/` and `/observatory/`, and everything the old configuration
  served outside the corpus, answered by `file_server` from exactly
  `<release>/site`. Their **bytes are not compared**: the migrated site is a
  rebuild of the hand-written landing page, and the Observatory golden test is
  what compares its text.
* `staged.symlinks` — no root the new configuration names and no file it
  resolves passes through a symlink below `/var/www`. This is the assertion for
  the configuration that works today and rots later: serving `<release>/corpus`
  through a symlink answers every URL correctly and is one `ln -sfn` away from
  serving something else.
* `staged.rollback` — the previous Caddyfile, adapted again afterwards, answers
  exactly as it did (roots included: it is the same configuration), binds its
  admin endpoint to no Unix socket, and every tree the dry-run read is
  byte-identical to how it found it.

Exit 1 names the assertion that did not hold and what it read instead: **stop,
and do not cut over.** The envelope is removed when the script exits; `--keep`
leaves it under `/var/www/lovspor-urls-rehearsal`.

**This one cannot run in CI either**, for the same reason: no `caddy` binary on
the runner. CI proves the comparison against committed `caddy adapt` captures
(`tests/unit/fixtures/caddy_adapt/`, with a negative fixture per assertion —
a configuration that drops a corpus URL, one that answers it from the wrong
tree, one that reaches the right tree through a symlink, and a tree changed
under the run). Whether *this* Caddy build adapts *this* box's two Caddyfiles
to those routes is a fact only the droplet reports.

Each rehearsal authorises half of the cutover; only both exiting 0 authorises
step 5. Then the preflight, which moves nothing:

```bash
sudo /opt/lovspor/app/.venv/bin/lovspor release migrate --check
```

Run bare, as shown: when the shell does not carry `LOVSPOR_DOMAIN`, the release commands
read it from `/etc/default/caddy-lovspor` — the file Caddy's own unit reads — and an adapt
that still fails names the variable rather than the fragment (issue #334).

`--check` moves nothing. It prints one line — the running configuration on
`localhost:2019` and its hash, the socket confirmed absent, the group and its
gid, and that this Caddy accepts the `|0660` creation-mode suffix — and refuses,
naming the reason, if the marker already exists, the socket is already there, a
backup Caddyfile or drop-in backup is already in place, the drop-in is neither
absent nor the pre-envelope one, a file already sits at the release fragment's
name or its `.next`, `/run/caddy` exists with anything in it or is not a
directory, Caddy is unreachable on TCP, the running configuration already names
a release, or the adapted configuration on disk does not match the running one.
Exit 0 or **stop here**; nothing has moved.

### 5. Build and cut over

```bash
sudo env CREDENTIALS_DIRECTORY=/etc/lovspor/credentials /opt/lovspor/app/deploy/digitalocean/publish-release.sh --migrate
```

About five minutes: ~4 min to render ~93k pages, then the link pass and a hash of
every page, then the cutover. It prints the three report lines —
`migrated: <id> (admin unix//run/caddy/admin.sock)`, the running configuration,
and the path of the kept previous Caddyfile.

The migration passes the same gates as any publication (#1262): without the
probe credential it is refused before the build, and a build whose hosted facts
are unobserved is not cut over. A box whose credential does not exist yet
(step 7 issues it) migrates degraded only on the owner's explicit decision —
`publish-release.sh --allow-degraded --migrate` — and its first
`deployment-capabilities.json` then records `hosted_state: unknown` with
`probe_credential_missing`. That is a truthful reading: the site says "not
attested (unobserved: …)" rather than claiming anything, and step 7 replaces it
with a document a credentialed observation produced.

If the reload at the end is refused, nothing public has changed — Caddy keeps
serving the previous configuration — but its admin endpoint may not be where it
was. Caddy v2.11.4 starts the admin endpoint the new configuration names (the
socket) before it starts the site; when the site then fails to start, it keeps
that socket and stops TCP `localhost:2019`, while still running the previous
configuration (#302). The command reads where Caddy answers after the refusal
and names the way out:

* **Caddy answers on the socket, running the previous configuration** (what
  v2.11.4 does): `--reconcile --abandon`. It puts the previous Caddyfile back at
  `/etc/caddy/Caddyfile` (keeping `/etc/caddy/Caddyfile.pre-envelope`) and
  delivers it from there to the socket — which moves the admin endpoint back to
  TCP — checks that nothing answers on the socket any more, removes the socket
  file Caddy leaves behind, then puts the drop-in back and consumes the backups.
  `--reconcile --complete` refuses here: the file on disk is the one Caddy just
  refused.
* **Caddy still answers on TCP**: `--reconcile --complete` (finish the cutover)
  or `--reconcile --abandon` (put the previous Caddyfile back; no reload).
* **Caddy answers on the socket, running the new configuration** (the load took
  after all): `--reconcile` finishes the cutover's last steps without a choice.
* **Caddy answers on neither address**: step 9's last resort.

`--reconcile` alone names the state, and moves something only in the third
case, which it finishes; `--abandon` takes the way back for whichever of the
first two it finds:

```bash
sudo /opt/lovspor/app/deploy/digitalocean/publish-release.sh --reconcile
sudo /opt/lovspor/app/deploy/digitalocean/publish-release.sh --reconcile --abandon
```

An interrupted abandon — a killed shell, a dropped SSH session — is finished by
running `--reconcile --abandon` again. Once the previous Caddyfile is back at
`/etc/caddy/Caddyfile` with `Caddyfile.pre-envelope` still beside it, holding
the same bytes, `--reconcile` names that state and `--abandon` finishes the
restore. If the two files differ it refuses and changes nothing: which one is
the previous Caddyfile is yours to say.

After an abandon, confirm the box is back where step 4 found it, fix what made
Caddy refuse the load (the error names it), and start again from the preflight:

```bash
curl -fsS localhost:2019/config/ | head -c 100; echo     # TCP answers again
sudo ls -la /run/caddy/                                  # no admin.sock
sudo /opt/lovspor/app/.venv/bin/lovspor release migrate --check
```

### 6. Verify

```bash
sudo /opt/lovspor/app/.venv/bin/lovspor release live
sudo /opt/lovspor/app/deploy/digitalocean/publish-release.sh --reconcile
sudo curl -fsS --unix-socket /run/caddy/admin.sock http://localhost/config/ | head -c 200; echo
curl -sS localhost:2019/config/; echo "exit=$? (connection refused is the pass)"
sudo stat -c '%a %U:%G %n' /run/caddy /run/caddy/admin.sock
sudo -u lovspor curl -sS --unix-socket /run/caddy/admin.sock http://localhost/config/; echo "exit=$? (permission denied is the pass)"
systemctl show caddy -p ExecReload      # must name --address unix//run/caddy/admin.sock
cat /var/www/lovspor-releases/ACTIVE
curl -fsS https://lovspor.no/ | head -c 300; echo
curl -fsS https://lovspor.no/observatory/ | head -c 300; echo
curl -fsS https://lovspor.no/lov/ | head -c 300; echo
curl -fsS https://lovspor.no/site-manifest.json | head -c 200; echo
curl -fsS https://lovspor.no/deployment-capabilities.json | head -c 400; echo
curl -fsSI https://lovspor.no/mcp | head -3
sudo tail -n 20 /var/log/caddy/lovspor.log
```

Four facts must hold: the socket exists, mode `660`, group `lovspor-release`;
root can read `/config/` through it; `lovspor` cannot; nothing answers on TCP.
Then prove the steady state — the ordinary reload path, and a restart, which
recreates the socket through `RuntimeDirectory=`:

```bash
sudo systemctl reload caddy && sudo /opt/lovspor/app/.venv/bin/lovspor release live
sudo systemctl restart caddy && sleep 2 && sudo stat -c '%a %U:%G %n' /run/caddy/admin.sock
sudo /opt/lovspor/app/.venv/bin/lovspor release live
```

A restart drops open connections for about a second, `/mcp` included — pick a
quiet minute.

### 7. The probe credential, then the first unit-driven release

```bash
sudo -u lovspor /opt/lovspor/app/.venv/bin/lovspor tokens issue --label site-probe --expires-in-days 30
# the lsp_… token prints ONCE — copy it now, and note the credential id
sudo install -d -m 700 -o root -g root /etc/lovspor/credentials
sudo sh -c 'umask 077 && printf "%s\n" "lsp_…" > /etc/lovspor/credentials/site-probe'
sudo stat -c '%a %U:%G %n' /etc/lovspor/credentials/site-probe   # 600 root:root
```

Then set that record's tiny limits — `max_in_flight` 1, `rate_per_minute` 6,
`rate_burst` 3, `daily_quota` 100, `paid_daily_quota` 1 — in
`/opt/lovspor/.config/lovspor/credentials.json`; the server re-reads the store on
change. Full rationale:
[`docs/mcp.md` § Release probe and drift check](../../docs/mcp.md#release-probe-and-drift-check).

```bash
sudo systemctl start lovspor-publish
sudo journalctl -u lovspor-publish -n 60 --no-pager
```

The observation now carries an authenticated call through the public path, so the
document's `state` — and with it the candidate's `release_key` — differs from the
first envelope's and the unit publishes a second one through the ordinary
transaction: `systemctl reload caddy` through the `ExecReload=` line, no
migration involved. That is the proof the steady state works end to end.

The build runs as the build user, which cannot open the root-only credential,
so `publish-release.sh` hands it over as stdin with `--probe-token-file -`:
the command reads the already-open fd 0. Naming `/dev/stdin` instead re-opens
the root-owned file by path, which the build user cannot do (issue #467): the
credential is then reported `probe credential unreadable: … Permission denied`
and step (b) recorded `unobserved, probe_credential_missing` — the same
degradation as any path the invoking user cannot read (issue #470), never an
exit 2.

Install and enable the drift check in the same operator run:

```bash
sudo install -m644 /opt/lovspor/app/deploy/digitalocean/lovspor-site-drift.service /etc/systemd/system/
sudo install -m644 /opt/lovspor/app/deploy/digitalocean/lovspor-site-drift.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl start lovspor-site-drift.service
sudo journalctl -u lovspor-site-drift -n 10 --no-pager     # exit 0, no drift
sudo systemctl enable --now lovspor-site-drift.timer
```

### 8. Retire the pre-envelope layout — separately, and last

`--retire` removes `/var/www/lovspor-current`, `/var/www/lovspor`, the old flat
release directories and — last, once every one of those is gone — the two
records the rollback restores from: the drop-in's,
`/etc/systemd/system/caddy.service.d/lovspor.conf.pre-envelope` (or
`lovspor.conf.pre-envelope.absent`, on a box that had no drop-in), and, the very
last path of all, `/etc/caddy/Caddyfile.pre-envelope`. It refuses unless the
host is reconciled and the marker exists, and it is
deliberately **not** part of the migration: until it is run, step 9's rollback
is still a working way back to the old site. Run it only after steps 6 and 7
have passed, and say out loud that there is no way back afterwards except a new
envelope release.

Run it once without `--yes`. That removes nothing: it prints the exact paths and
exits 1. Read them, then re-run with `--yes`.

```bash
sudo /opt/lovspor/app/deploy/digitalocean/publish-release.sh --retire
# read the list, then:
sudo /opt/lovspor/app/deploy/digitalocean/publish-release.sh --retire --yes
ls -la /var/www/ /etc/caddy/
```

The confirmation is a flag, never a prompt: this runs unattended often enough
that a missing `--yes` must fail closed rather than depend on a terminal.

### 9. Rollback, at any point before step 8

Once step 8 has run there is no way back: it removes both `.pre-envelope`
backups with everything that Caddyfile serves, and `--migrate-rollback` refuses
the moment either of those two files is absent — or is a symlink rather than the
file the migration wrote, which is not a source it will read or move.

Before the cutover's reload succeeded, `--migrate-rollback` reads where Caddy
answers and takes the matching way back: on TCP it is the file restore (the
same as `--reconcile --abandon`); on the socket — a refused cutover load
(step 5) leaves it there — it is the reload below. After the reload succeeded:

```bash
sudo /opt/lovspor/app/deploy/digitalocean/publish-release.sh --migrate-rollback
curl -fsS localhost:2019/config/ | head -c 100; echo    # TCP answers again
sudo ls -la /run/caddy/ 2>&1                            # no admin.sock: the rollback removed it
systemctl show caddy -p ExecReload                      # back to the stock line
```

If it is interrupted while `Caddyfile.pre-envelope` still stands beside an
identical `/etc/caddy/Caddyfile`, `--reconcile --abandon` finishes it (step 5).

It puts the previous Caddyfile back at `/etc/caddy/Caddyfile`, keeping
`/etc/caddy/Caddyfile.pre-envelope`, and delivers it from there explicitly to
the socket: Caddy writes the path of the Caddyfile it loads into the
configuration it runs (#316), so only from its own path does it run exactly
what it ran before the migration. The previous Caddyfile has no global options
block, so the stock reload line would derive TCP and reach nothing. It then
checks that TCP answers with a
configuration naming no release and that nothing answers on the socket any
more. It does not go by the socket file: Caddy v2.11.4 leaves that file behind
when it stops a socket admin endpoint, so the rollback removes it — a socket,
never a symlink or any other file at that name, which it refuses — and only
then removes the marker, puts the files back and the `ExecReload=` pair with
them, and leaves the admin endpoint on TCP. It refuses once a second envelope
release has happened (the marker has a `previous`): that is
`publish-release.sh --rollback`, the ordinary one. It also refuses the moment
either `.pre-envelope` backup is gone — after step 8 there is no way back to
the old site, only a new envelope release. And if its reload back is itself
refused, Caddy may already answer on TCP while still serving the envelope, so a
second `--migrate-rollback` refuses the file restore it would otherwise take
there and names `release migrate --rollback --offline` (below), which restarts
`caddy` onto the previous Caddyfile.

#### Last resort: Caddy answers on neither address

Every command above reads Caddy's running configuration first, so all of them
refuse with `precondition Caddy admin reachable unmet` (exit 3) on a box that
will not load the configuration on disk — no socket, and nothing on TCP either.
That is the state with the fewest ways out, so it has an explicit one:

```bash
sudo /opt/lovspor/app/.venv/bin/lovspor release migrate --rollback --offline
```

It dials nothing. It removes the marker, restores `/etc/caddy/Caddyfile` from
`/etc/caddy/Caddyfile.pre-envelope`, puts the drop-in back from its own backup
(absent if it was absent) and runs `systemctl restart caddy`, which loads the
file on disk whole. Both backups are copied, not moved, and removed only after
the restart worked, so if the command dies before that — a lost SSH session, a
kill — running it again finishes the job. After a successful restart it removes a socket file left at
`/run/caddy/admin.sock`: with the drop-in restored, `RuntimeDirectory=` no
longer clears `/run/caddy` when Caddy stops, so nothing else would, and
`migrate --check` refuses a socket that is already there. Then verify by
hand — it reports what it did, it does not observe the result:

```bash
systemctl status caddy --no-pager | head -5
curl -fsS localhost:2019/config/ | head -c 100; echo    # TCP answers again
curl -fsS https://lovspor.no/ | head -c 200; echo
```

If the CLI itself is what is broken — a bad `uv sync`, a checkout mid-pull —
both restored files, by hand. The Caddyfile alone is not enough: the drop-in on
disk is the migration's, and leaving it is a `caddy.service` whose `ExecReload=`
dials a socket that is about to stop existing.

```bash
DROP_IN=/etc/systemd/system/caddy.service.d/lovspor.conf
sudo cp /etc/caddy/Caddyfile.pre-envelope /etc/caddy/Caddyfile
# Which of the two records exists is the whole answer, and the bytes of
# "$DROP_IN.pre-envelope" are never second-guessed: an empty one is an empty
# drop-in. Look first: `ls -l /etc/systemd/system/caddy.service.d/`.
if sudo test -e "$DROP_IN.pre-envelope.absent"; then
	sudo rm -f "$DROP_IN"
else
	sudo cp "$DROP_IN.pre-envelope" "$DROP_IN"
fi
sudo systemctl daemon-reload
sudo systemctl restart caddy
sudo test -S /run/caddy/admin.sock && sudo rm /run/caddy/admin.sock
```

That leaves the marker, the release fragment and both backups behind, so
afterwards run `lovspor release migrate --rollback --offline` (or delete
`/var/www/lovspor-releases/ACTIVE`) before attempting the migration again — a
marker with the pre-envelope Caddyfile serving is a state `migrate` refuses.

## Probe credential rotation

The `site-probe` token is issued with `--expires-in-days 30`. The hour after it
lapses, `lovspor-site-drift.service` fails with `probe_credential_rejected` and
`systemctl --failed` shows it — the check names it, but a lapse is still an
avoidable failed unit.

Record the issue date here when step 7 runs, and rotate before it:

| Issued (UTC) | Credential id | Due |
|---|---|---|
| _record at step 7_ | _record at step 7_ | issued + 30 days |

To rotate: issue a new token with the same label, write the file the same way,
revoke the old id with `lovspor tokens revoke <id>`, then release again — the
served document must be one the new credential produced, or the next drift check
compares against a document only the old one could have made. The full
contract is in
[`docs/mcp.md` § Release probe and drift check](../../docs/mcp.md#release-probe-and-drift-check).

---

## What was verified locally vs. on the droplet

Built and checked on a dev machine before any droplet exists:

- ✅ `lovspor mcp-http` (the exact command the unit runs) **warms, binds, and
  serves**; `/healthz` + `/readyz` return 200; the `/mcp` surface **401s without a
  bearer token and accepts a valid one** (auth + quota enforcement is live).
- ✅ Memory figures above are measured, not estimated.

Verified only on the live droplet (the well-trodden last mile):

- Let's Encrypt issuance (needs public IP + DNS), `apt` installs on fresh Ubuntu,
  systemd activation. Caddy's automatic HTTPS makes this the least fragile part.

## Notes

- **nginx + certbot alternative:** if you'd rather match your other boxes, drop the
  Caddyfile and put the app behind an nginx vhost with a certbot (`--nginx`) cert
  for the same `proxy_pass http://127.0.0.1:8000`. Caddy is the default here purely
  because auto-HTTPS on a clean public droplet is one file and zero cron.
- **Secrets never enter git.** `/etc/lovspor/lovspor.env` holds `OPENAI_API_KEY`;
  the credential store lives at `/opt/lovspor/.config/lovspor/credentials.json`.
- **Cost:** $12/mo droplet + $0 TLS. Egress for a text MCP stays well under any cap.
