# CI push identity: the `lovspor-ci-push` GitHub App

Owner decision 2026-12-10 on #1254 (proposal: `docs/proposals/ci-push-github-app.md`).
The PR Pipeline and the mutation remediation push test-only commits to pull-request
branches. They now push as a dedicated GitHub App, `lovspor-ci-push`, instead of
the personal access token `LOVSPOR_CI_PUSH_TOKEN`.

## The rules this identity keeps

- **Permissions:** Repository Contents read and write, Metadata read. Nothing else:
  no Workflows, Pull requests, Issues, Administration or Actions permission.
- **Installation:** `bartoszkobylinski/lovspor` only.
- **Rulesets:** never a bypass actor on any ruleset (`main-branch-protection`
  included). The App pushes to pull-request branches, never to `main`.
- **Key in CI, by exception:** the private key is stored as the Actions secret
  `LOVSPOR_CI_APP_PRIVATE_KEY`. This exception is the owner's, dated
  2026-12-10, and covers **only this identity**. Every Forarbeider rule stays as
  written in `docs/forarbeider-fc10-owner-checklist.md`, line 10 included. The
  publication, witness and auditor identities do not change.
- **Not on agent hosts:** the key and every token minted from it appear only in
  jobs on GitHub-hosted runners. No job on `[self-hosted, ...]` references them,
  and a unit test enforces that.
- **Never on a runner that ran the agent's code:** the push happens in its own
  job on a fresh hosted runner (see "Trust boundary" below). That job mints the
  write token after it has verified the commit, holds `contents: write` on
  `lovspor` only, keeps the token in the push step's environment (never in
  `.git/config`), and revokes it as the step ends. The PAT fallback lives in
  the same job, under the same rules.
- **Key rotation every 90 days**, recorded in the repository variable
  `LOVSPOR_CI_APP_KEY_ROTATED_AT`. The daily `token-expiry.yml` run opens an
  issue 30 days before the rotation is due, and escalates it at 14, 7 and 1 day.
  It files the issue with the run's own `GITHUB_TOKEN`, so a broken key cannot
  silence its own alert. The same run opens a separate issue when the key stops
  working, and another when the App can reach any repository besides `lovspor`.

Only the owner creates, installs, rotates or revokes this App and its keys. No
agent, tool or script does, and no agent ever sees the private key.

## Trust boundary

The jobs that run the agent's tests (`codex-tests` in `pr-pipeline.yml`,
`remediate-verify` in `mutation-remediation.yml`) execute code the agent wrote
and the code under test. Anything that ran there can outlive its step on that
runner, for example as a background process reading a later step's
environment, or by rewriting `.git` or the files that later steps read. A
separate step on the same runner is therefore not a boundary. Those jobs hold
no write credential at all: neither the App key nor the PAT.

Each lane hands its round to a push job (`codex-push`, `remediate-push`) on a
fresh GitHub-hosted runner:

1. **Hand-over.** The test job builds the one marker commit, writes it as a git
   bundle and uploads it as the artifact `agent-commit-<head>` (or
   `remediation-commit-<head>`), kept for one day. It declares the commit id as a
   job output.
2. **Trusted helpers.** The push job checks out `scripts/ci` from the
   workflow's own tree: the pull request's merge commit for the PR Pipeline,
   the default branch for the remediation (a `workflow_run` workflow). The
   scope guard keeps the agent out of `scripts/ci` in every round.
3. **Clean base.** It checks out the round's base commit (`before_sha`) in
   `subject/`, without a credential, and never checks out the agent's commit.
4. **Verification, before any credential exists**
   (`scripts/ci/verify_agent_commit.sh`). The bundle must carry exactly the
   declared commit. That commit must have exactly one parent, the base. Its
   author and committer must be the pinned `<author>-ci` identity, and its
   message exactly the pinned marker. Its changes must pass the lane's scope
   guard (`assert_codex_scope.sh <base> <lane> <commit>`: allowlist, protected
   contracts, no deleted test), and it must add no symlink and no submodule.
   Git checks every object against its id as it fetches the bundle, so the id
   pins the content.
5. **Mint and push.** Only then does the job mint the App token, or take the PAT
   when the App is not configured. It pushes the verified commit id to the PR
   branch, never by force: a branch that moved since the base refuses it.
6. **Escalation.** A failed verification, mint or push, or a cancelled job,
   labels the PR and comments on it: `needs-human:pipeline`, or
   `needs-human:mutation` for the remediation.

Nothing from the agent's tree runs in the push job: no `uv`, no Python, no test.
`follow-up` waits on the push job's `pushed` output, and `ready` still stands
down on any round that handed over a commit. The commit's tests still carry
the agent's content by design. The run that GitHub starts on the pushed head
runs them again under every required check.

The residual risk is narrow. Code in the test job could replace the bundle with
a different commit that passes every check above: the same identity, the same
message, tests only. Such a commit changes only what the agent could have
written anyway, and the run on the pushed head runs it again. It cannot reach a
credential.

## Revocation and cancellation

- **Immediate.** The push step revokes an App token in an `EXIT` trap
  (`DELETE /installation/token`). The trap runs when the step succeeds, fails,
  or is stopped with SIGINT or SIGTERM, which is how the runner cancels a step.
- **Fallback.** `actions/create-github-app-token` keeps its own revocation:
  `skip-token-revoke` is not set. Its post step runs at the end of the job,
  after a cancelled job too. A token the trap already revoked produces only a
  warning there (`Token revocation failed`), never a failed job.
- **Neither ran.** If the runner itself is lost, or the post step never runs,
  the token lapses one hour after it was minted.
- **The PAT** is not revoked per run. It is a long-lived secret, held only by
  the push jobs and the `push-token` check until it is retired.
- **A cancelled push job** labels the PR and comments, and its bundle stays
  available for a day. A cancelled test job never reaches the push job, so
  nothing is minted.

## Owner-only provisioning (once)

Do these steps in order, in a browser signed in as the owner and a terminal with
`gh` authenticated as the owner. The key and its rotation date go in first. The
installation, the permissions and the rulesets are checked next. Setting
`LOVSPOR_CI_APP_CLIENT_ID` comes last: that variable is the switch that moves
both push lanes onto the App. Until then they push with the PAT, as before.

1. **Create the App.** Open https://github.com/settings/apps/new and fill in:
   - GitHub App name: `lovspor-ci-push`
   - Homepage URL: `https://github.com/bartoszkobylinski/lovspor`
   - Webhook: clear **Active**. The App receives no events.
   - Repository permissions: **Contents: Read and write**. Metadata becomes
     **Read-only** by itself. Leave every other permission at **No access**.
   - Account permissions: none.
   - Where can this GitHub App be installed: **Only on this account**.

   Select **Create GitHub App**.
2. **Note the Client ID.** It is shown on the App's settings page, as
   `Client ID: Iv23...`. It is not a secret.
3. **Generate a private key.** On the same page, under **Private keys**, select
   **Generate a private key**. The browser downloads a `.pem` file. Keep it on
   your machine only, and never paste it into a chat, an issue or a PR.
4. **Install the App on `lovspor` only.** In the left menu select **Install
   App**, then **Install** next to your account. Choose **Only select
   repositories**, pick `lovspor` and nothing else, then select **Install**.
5. **Store the key and its rotation date, not yet the Client ID.** In the
   terminal, with the path of the downloaded file filled in:

   ```bash
   gh secret set LOVSPOR_CI_APP_PRIVATE_KEY --repo bartoszkobylinski/lovspor < "<path to the downloaded .pem>"
   gh variable set LOVSPOR_CI_APP_KEY_ROTATED_AT --repo bartoszkobylinski/lovspor --body "$(date -u +%Y-%m-%d)"
   rm -P "<path to the downloaded .pem>"
   ```

   The last line deletes the local copy. If you want to keep one, store it in
   your password manager, never in a repository.
6. **Check the installation's permissions.** Open
   https://github.com/settings/installations, then **Configure** next to
   `lovspor-ci-push`. Under **Permissions** the page must list exactly
   **Read access to metadata** and **Read and write access to code**. Under
   **Repository access** it must say **Only select repositories** with `lovspor`
   alone.
7. **Confirm that no ruleset lets the App bypass it.** This prints every
   ruleset's bypass list. `lovspor-ci-push` must appear in none of them:

   ```bash
   for id in $(gh api repos/bartoszkobylinski/lovspor/rulesets --jq '.[].id'); do gh api repos/bartoszkobylinski/lovspor/rulesets/$id --jq '"\(.name): \(.bypass_actors)"'; done
   ```
8. **Validate the key, the installation's scope and the rotation date**, still
   before activation. The Client ID goes in as a one-off input of this run:

   ```bash
   gh workflow run token-expiry.yml --repo bartoszkobylinski/lovspor -f app_client_id="<Client ID from step 2>"
   ```

   In the run, job `ci-app-key` should end green with
   `LOVSPOR_CI_APP_PRIVATE_KEY is due for rotation <date> (90.0 days from now)`.
   A key that cannot mint, or an installation that reaches any repository besides
   `lovspor`, fails the job and opens an issue that says what is wrong. Do not go
   on until this run is green.
9. **Activate.** Only now set the switch:

   ```bash
   gh variable set LOVSPOR_CI_APP_CLIENT_ID --repo bartoszkobylinski/lovspor --body "<Client ID from step 2>"
   ```

From step 9 on, both push lanes push as the App, and the daily `ci-app-key` check
runs on its own. Before step 9 they push with the PAT, as they always have.

## Verification after provisioning

- **The push starts the pipeline:** on the next ready PR where the independent
  author writes a test, the commit `test: add independent coverage for PR #N`
  lands on the head, a new PR Pipeline run starts on it, and the `follow-up`
  job ends green.
- **The pusher is the App:** the push event names `lovspor-ci-push[bot]`:

  ```bash
  gh api repos/bartoszkobylinski/lovspor/events --jq '.[] | select(.type=="PushEvent") | "\(.actor.login) \(.payload.ref)"' | head -5
  ```
- **The step summary says which identity pushed:** in job `codex-push` (or
  `remediate-push`), `Pushed as the lovspor-ci-push App.`

## Key rotation (every 90 days, or at once after any suspected leak)

1. At https://github.com/settings/apps/lovspor-ci-push, under **Private
   keys**, select **Generate a private key**.
2. Store the new key and record the date:

   ```bash
   gh secret set LOVSPOR_CI_APP_PRIVATE_KEY --repo bartoszkobylinski/lovspor < "<path to the new .pem>"
   gh variable set LOVSPOR_CI_APP_KEY_ROTATED_AT --repo bartoszkobylinski/lovspor --body "$(date -u +%Y-%m-%d)"
   rm -P "<path to the new .pem>"
   ```
3. On the same settings page, **Delete** the old key. There must be exactly one
   key left.
4. `gh workflow run token-expiry.yml --repo bartoszkobylinski/lovspor`. The
   rotation issue closes itself once the run passes.

After a suspected leak, do step 3 first. Every token minted with the old key
lapses within an hour.

## Rollback to the PAT

As long as `LOVSPOR_CI_PUSH_TOKEN` exists, one command returns both lanes to it.
Nothing else has to change:

```bash
gh variable delete LOVSPOR_CI_APP_CLIENT_ID --repo bartoszkobylinski/lovspor
```

Restore the App with step 9.

## Retiring the PAT (after two weeks without a credential failure)

The PAT stays in place for rollback until the App has pushed without a
credential failure for two weeks. Then:

1. Revoke the token behind `LOVSPOR_CI_PUSH_TOKEN` (regenerated on 2026-12-10) at
   https://github.com/settings/personal-access-tokens.
2. A PR removes every reference to `LOVSPOR_CI_PUSH_TOKEN`: the PAT fallback in
   the push steps of `codex-push` and `remediate-push`, the `push-token` job of
   `token-expiry.yml`, and the docs.
3. After that PR merges:

   ```bash
   gh secret delete LOVSPOR_CI_PUSH_TOKEN --repo bartoszkobylinski/lovspor
   ```
