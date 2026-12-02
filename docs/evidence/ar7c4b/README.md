# AR7c-4B live GitHub probes (#1077, #1071, #1046)

Live evidence of GitHub behaviour that AR7c assumes, gathered on **disposable
resources only**. Lovspor's own repositories are refused by name before any
request (`scripts/probes/ar7c4b_github_probe.py`, `NEVER`).

## Environment

- **Account:** `bartoszkobylinski` (personal account).
- **Credential:** the owner's `gh` token, scopes `repo`, `read:org`, `gist`
  and `project`. It is held by `gh` and never read, printed or recorded by
  the probe.
- **Disposable repositories**, each private, not a fork, and with the
  description `DISPOSABLE AR7c-4B probe (#1077, #1046); safe to delete`:
  - `bartoszkobylinski/lovspor-ar7c4b-probe-20261130`, created by the ruleset
    probe;
  - `bartoszkobylinski/lovspor-ar7c4b-probe-20261130-b`, created for #1077.
- **Test GitHub App (#1077):** `lovspor-ar7c4b-probe-20261201`, App id
  6006714, owned by `bartoszkobylinski`, created by the owner in the web UI.
  Its permissions are `metadata: read` only, with no webhook and no events.
  Installation 187818452 on the user account `bartoszkobylinski` has
  `repository_selection: selected` and covers only the two disposable
  repositories. The owner checked this on the installation's settings page,
  and `GET /repos/bartoszkobylinski/lovspor/installation` with the App JWT
  returns `404`. The App's private key is kept outside every repository with
  mode `600`, and is never printed or recorded.
- **API version:** `2022-11-28` was requested; GitHub's
  `X-GitHub-Api-Version-Selected` confirms it.
- **Sanitizing:** the first capture still held one short-lived token, the
  `?token=` of a private repository's raw `download_url`. Gitleaks found it
  before any commit. The sanitizer now redacts it, and the recorded file was
  passed through the fixed sanitizer once more. That pass changed only token
  values.
- **Runs:** 2026-11-30, 15:46:34Z and 15:48:11Z. `rulesets-live.json` holds
  the second run. The first run gave the same verdicts; it predates the two
  admin verdicts that were added for the second run.
- **Installation-scope run:** 2026-12-01, 10:57:34–10:57:37 UTC, once.
  `installation-scope-live.json` holds it. Both minted installation tokens
  are recorded as `<redacted>`.
- **Suspension run:** 2026-12-01, 11:48:06–11:48:11 UTC, once, after the
  owner's explicit authorization of one temporary suspension and restoration
  of installation 187818452. Before the run, the owner checked the
  installation's settings page between 11:26 and 11:46 UTC. That check is
  recorded as an interval in the local approval record (`reviewed_at`), which
  stays outside the repository. Every pre-suspension guard passed. The
  installation was suspended for about two seconds (`PUT` at 11:48:09, the
  unsuspend `DELETE` at 11:48:11). A separate read-only check at 11:48:29 UTC
  showed it unsuspended, with an unchanged scope. `suspension-live.json`
  holds the run; its two minted tokens are recorded as `<redacted>`.

Before any mutation, the probe requires the exact opt-in
`LOVSPOR_LIVE_GITHUB_PROBE=i-understand-this-mutates-a-disposable-github-repository`,
an allowlisted name, and GitHub's own view of the repository showing it
private, not a fork and with the marker. Live probes never run in CI. The
offline tests in `tests/unit/test_ar7c4b_probes.py` cover only the guards,
the sanitizer, the classification and the cleanup.

## Results

| Assumption | Result | Evidence |
|---|---|---|
| A tag `update` rule blocks moving a matching tag through the REST API | **LIVE VERIFIED** | `PATCH git/refs/tags/forarbeider-attestation-<sha>` → `422` "Repository rule violations found / Cannot update this protected ref", also for a tag created before the ruleset; the control tag moved (`200`) |
| …and through `git push --force` | **LIVE VERIFIED** | `[remote rejected] (push declined due to repository rule violations)`, `GH013`; the control tag moved |
| A tag `deletion` rule blocks deleting a matching tag | **LIVE VERIFIED** | API `422` "Cannot delete this tag"; `git push :<tag>` `GH013`; the control tag was deleted (`204`) |
| A tag creation stays allowed under `update` and `deletion` rules | **LIVE VERIFIED** | `POST git/refs` for a new matching tag → `201` |
| A `non_fast_forward` rule blocks force-pushing `main` and a matching branch | **LIVE VERIFIED** | API `422` "Cannot force-push to this branch" for `main` and `probe-protected-*`; `git push --force` to `main` `GH013`; the control branch was forced (`200`) |
| A `deletion` rule blocks deleting a matching branch | **LIVE VERIFIED** | API `422` "Cannot delete this branch"; the control branch was deleted (`204`) |
| An admin reader is shown `bypass_actors` | **LIVE VERIFIED** | `GET rulesets/<id>` as the owner returns `bypass_actors: []` |
| An admin not listed as a bypass actor is bound by the ruleset | **LIVE VERIFIED** | `current_user_can_bypass: "never"`, and every protected change by the owner was refused by a rule |
| `GET /installation/repositories` lists every repository of the installation | **LIVE VERIFIED** | with `per_page=100`, it listed exactly `…-20261130` and `…-20261130-b`, the installed set (`installation-scope-live.json`) |
| `total_count` is the installation's scope | **LIVE VERIFIED** | `total_count` 2 for 2 repositories, also on a `per_page=1` page that holds one |
| A single page can hide repositories, and says so with `Link: rel="next"` | **LIVE VERIFIED** | `per_page=1` listed 1 repository, with `Link: <…per_page=1&page=2>; rel="next", …; rel="last"` |
| A token restricted with `repository_ids` lists only those | **LIVE VERIFIED** | the mint response names one repository; that token's listing has `total_count` 1 and that repository |
| A suspended installation cannot mint a token | **LIVE VERIFIED** | after `PUT …/suspended` → `204`, `POST …/access_tokens` → `403` "This installation has been suspended" (`suspension-live.json`) |
| A token minted before the suspension stops working | **LIVE VERIFIED** | `GET /installation/repositories` with the earlier token → `403` "This GitHub App installation is currently suspended." |
| The App JWT still reads a suspended installation and sees `suspended_at` | **LIVE VERIFIED** | `GET /app/installations/187818452` → `200`, `suspended_at` `2026-12-01T11:48:09Z`, `suspended_by` the App's bot |
| The installation can be restored, and the restoration is checked | **LIVE VERIFIED** | `DELETE …/suspended` → `204`; `suspended_at` then `null`; a fresh token minted (`201`). Exit code `0`, no incident, no failure |

How a rule refusal is told apart from an authentication or permission
refusal (`rule_violation`):
- through the API: a `422` whose message names repository rules;
- through `git push`: a rejection naming rule violations or `GH013`.

A `401`, a `403`, a `404`, or a `422` for another reason is never counted.
Each protected attempt was paired with an unprotected control ref, changed in
the same way by the same credential, and every control succeeded.

What the ruleset runs do **not** show:
- that GitHub enforces the same rules at another time, or on another
  repository or plan;
- anything about bypass actors other than "none".

The verdicts keep naming `github_enforces_what_its_api_reports`, now beside
`tag_and_branch_rule_enforcement_was_live_probed_once_on_2026_11_30_not_on_every_run`.

What the installation-scope run does **not** show:
- that following `rel="next"` yields the rest of the repositories. The
  installation-scope probe did not fetch page 2. The suspension guard
  (`_all_repositories`) ran live in the suspension run with `per_page=100`
  and listed both repositories on page 1, so it had no next page to follow.
  Before that run, a separate read-only dry run of the suspension guard,
  with `per_page=1`, followed `rel="next"` to page 2 and succeeded. That dry
  run is not part of the committed evidence: no committed JSON file records
  a page-2 request (the `page=2` URL appears only inside a `Link` header);
- completeness for a larger installation: only two repositories were
  tested, so the `per_page=100` listing fits on one page;
- repeatability: it is one live execution;
- universal GitHub behaviour at another time, or on another account or plan.

What the suspension run does **not** show:
- how long an earlier token stays refused, or whether it works again after
  the restoration: it was not re-read after the unsuspend;
- suspension of an organization installation, or by another actor such as
  the account owner in the web UI;
- repeatability: it is one live execution.

## #1077: how the installation probes are run

Both probes ran once on 2026-12-01. Both need a test GitHub App. Creating one and installing it are owner
acts in GitHub's web UI; no token the probe holds can do either.

1. Create a GitHub App: Settings → Developer settings → GitHub Apps → New.
   - Name: `lovspor-ar7c4b-probe-<suffix>`, matching `ALLOWED_APP`.
   - Webhook: inactive.
   - Repository permissions: Metadata, read-only. Nothing else.
   - Where it can be installed: only on this account.
2. Generate a private key, store it outside every repository, then run
   `chmod 600 <key.pem>`.
3. Install the App with "Only select repositories". Select
   `lovspor-ar7c4b-probe-20261130` and `lovspor-ar7c4b-probe-20261130-b`.
   Note the installation id from the installation's settings URL.
4. Run, from the repository root:

   ```bash
   export LOVSPOR_LIVE_GITHUB_PROBE=i-understand-this-mutates-a-disposable-github-repository
   .venv/bin/python -m scripts.probes.ar7c4b_github_probe installation-scope \
     --app-id <APP_ID> --key-file <key.pem> --installation-id <INSTALLATION_ID> \
     --expect bartoszkobylinski/lovspor-ar7c4b-probe-20261130 bartoszkobylinski/lovspor-ar7c4b-probe-20261130-b \
     --out docs/evidence/ar7c4b/installation-scope-live.json
   .venv/bin/python -m scripts.probes.ar7c4b_github_probe suspension \
     --app-id <APP_ID> --key-file <key.pem> --installation-id <INSTALLATION_ID> \
     --approval <approval.json> \
     --out docs/evidence/ar7c4b/suspension-live.json
   ```

5. **Before `suspension`**, check the installation's settings page and write
   the approval record. The listing from `installation-scope` is not enough:
   whether that listing is complete is itself what #1077 tests.

   ```json
   {"app_id": <APP_ID>, "app_slug": "lovspor-ar7c4b-probe-<suffix>",
    "installation_id": <INSTALLATION_ID>, "account": "bartoszkobylinski",
    "repositories": ["bartoszkobylinski/lovspor-ar7c4b-probe-20261130",
                     "bartoszkobylinski/lovspor-ar7c4b-probe-20261130-b"],
    "reviewed_at": "<UTC time you checked the settings page>"}
   ```

   `suspension` refuses **before** `PUT .../suspended` unless all of these
   hold (`scripts/probes/ar7c4b_suspension.py`):
   - the record has exactly these fields, and it names allowlisted
     disposable repositories, the owner's account, and an allowlisted App;
   - `GET /app` is that App, registered with `metadata: read` only;
   - the installation is the recorded one: same App, the owner's account,
     `selected` repositories, `metadata: read` only, not suspended;
   - every page of `GET /installation/repositories` was read through
     `Link: rel="next"`:
     - with one `total_count` and that many distinct repositories;
     - with no unreadable page, and with no more than 10 pages;
     - listing exactly the recorded repositories, and not none;
   - for each recorded repository, `GET /repos/<repo>/installation` (JWT)
     names the recorded installation.

   A suspension counts only on a `204`. A `PUT` that raised may still have
   reached GitHub, so it is treated as possibly suspended. Either way, the
   `finally` block always unsuspends and then checks three things: a `204`,
   `suspended_at` cleared, and a fresh token.

   A failure after the `PUT` is recorded in the report's `failure` field
   (stage, error, what is known about the suspension). The suspension
   verdicts then become `INCONCLUSIVE`. The report is always written, and the
   command exits:
   - 3 if the restoration failed or could not be confirmed, even beside a
     probe failure; the report's `incident` holds the recovery steps;
   - 4 if the probe failed but the restoration was checked;
   - 0 otherwise.

## Cleanup and recovery

- **Rulesets:** the probe deleted both of its rulesets (`204`), and
  `gh api repos/<repo>/rulesets` returns `[]`.
- **Repositories:** the probe's token cannot delete them. The owner runs:

  ```bash
  gh auth refresh -h github.com -s delete_repo
  gh repo delete bartoszkobylinski/lovspor-ar7c4b-probe-20261130 --yes
  gh repo delete bartoszkobylinski/lovspor-ar7c4b-probe-20261130-b --yes
  ```

- **A test installation left suspended:** send
  `DELETE /app/installations/<id>/suspended` with the App's JWT, or unsuspend
  it in the App's installation settings.
- **The test App:** delete it in Developer settings after the probes.
