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
- **Minimal exposure on hosted runners:** each lane mints its write token in the
  step directly before the push, after the tests and the agent's code have
  run. It holds `contents: write` on `lovspor` only, lives in that one step's
  environment (never in `.git/config`), and is revoked when the step ends.
- **Key rotation every 90 days**, recorded in the repository variable
  `LOVSPOR_CI_APP_KEY_ROTATED_AT`. The daily `token-expiry.yml` run opens an
  issue 30 days before the rotation is due, and escalates it at 14, 7 and 1 day.
  It files the issue with the run's own `GITHUB_TOKEN`, so a broken key cannot
  silence its own alert. The same run opens a separate issue when the key stops
  working, and another when the App can reach any repository besides `lovspor`.

Only the owner creates, installs, rotates or revokes this App and its keys. No
agent, tool or script does, and no agent ever sees the private key.

## Owner-only provisioning (once)

Do these steps in order, in a browser signed in as the owner and a terminal with
`gh` authenticated as the owner.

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
5. **Store the identity in the repository.** In the terminal, with the path of
   the downloaded file and the Client ID filled in:

   ```bash
   gh variable set LOVSPOR_CI_APP_CLIENT_ID --repo bartoszkobylinski/lovspor --body "<Client ID from step 2>"
   gh secret set LOVSPOR_CI_APP_PRIVATE_KEY --repo bartoszkobylinski/lovspor < "<path to the downloaded .pem>"
   gh variable set LOVSPOR_CI_APP_KEY_ROTATED_AT --repo bartoszkobylinski/lovspor --body "$(date -u +%Y-%m-%d)"
   rm -P "<path to the downloaded .pem>"
   ```

   The last line deletes the local copy. If you want to keep one, store it in
   your password manager, never in a repository.
6. **Confirm that no ruleset lets the App bypass it.** This prints every
   ruleset's bypass list. `lovspor-ci-push` must appear in none of them:

   ```bash
   for id in $(gh api repos/bartoszkobylinski/lovspor/rulesets --jq '.[].id'); do gh api repos/bartoszkobylinski/lovspor/rulesets/$id --jq '"\(.name): \(.bypass_actors)"'; done
   ```
7. **Check the key, the scope and the rotation date:**

   ```bash
   gh workflow run token-expiry.yml --repo bartoszkobylinski/lovspor
   ```

   In the run, job `ci-app-key` should end green with
   `LOVSPOR_CI_APP_PRIVATE_KEY is due for rotation <date> (90.0 days from now)`.
   A failure opens an issue that says what is wrong.

From step 5 on, both push lanes push as the App. Before step 5 they push with
the PAT, as they always have.

## Verification after provisioning

- **The push starts the pipeline:** on the next ready PR where the independent
  author writes a test, the commit `test: add independent coverage for PR #N`
  lands on the head, a new PR Pipeline run starts on it, and the `follow-up`
  job ends green.
- **The pusher is the App:** the push event names `lovspor-ci-push[bot]`:

  ```bash
  gh api repos/bartoszkobylinski/lovspor/events --jq '.[] | select(.type=="PushEvent") | "\(.actor.login) \(.payload.ref)"' | head -5
  ```
- **The step summary says which identity pushed:** `pushed as the lovspor-ci-push App`.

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

Restore the App with step 5's first line.

## Retiring the PAT (after two weeks without a credential failure)

The PAT stays in place for rollback until the App has pushed without a
credential failure for two weeks. Then:

1. Revoke the token behind `LOVSPOR_CI_PUSH_TOKEN` (regenerated on 2026-12-10) at
   https://github.com/settings/personal-access-tokens.
2. A PR removes every reference to `LOVSPOR_CI_PUSH_TOKEN`: the PAT fallback in
   both push steps, the `push-token` job of `token-expiry.yml`, and the docs.
3. After that PR merges:

   ```bash
   gh secret delete LOVSPOR_CI_PUSH_TOKEN --repo bartoszkobylinski/lovspor
   ```
