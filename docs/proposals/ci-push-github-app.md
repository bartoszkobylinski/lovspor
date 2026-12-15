# Proposal: replace the CI push PAT with a dedicated GitHub App

Status: **decided 2026-12-10** (section 11). Implementation and owner steps:
`docs/ci-push-app.md`. As proposed: nothing here has been created,
installed or configured. Context: incident #1244 (the PAT expired on
2026-12-09 and blocked every PR at `codex-tests`), alerting #1250.

## 1. Where we are

`LOVSPOR_CI_PUSH_TOKEN` is a fine-grained personal access token. The owner
regenerated it on 2026-12-10 to recover from #1244, and it now **has no expiry
date** (Token Expiry run 48541316776: "accepted and reports no expiry date").
That was the right move for the recovery, but it is a **temporary measure**:

- a non-expiring PAT that leaks stays valid until someone notices;
- it acts as the owner's GitHub account, not as a named machine;
- what it may do is fixed when it is issued, not per run.

Until this proposal is carried out, the expiry alert from #1250 watches the
token. The owner may give it an expiry date again at any time (section 7, step
0); the alert then opens an issue 30 days ahead.

## 2. Inventory: every consumer of `LOVSPOR_CI_PUSH_TOKEN`

Read from `main` on 2026-12-10.

| # | Workflow, job | Runner | Use |
|---|---|---|---|
| C1 | `pr-pipeline.yml` `codex-tests` (`actions/checkout`, line 700) | `ubuntu-latest` (hosted) | checks out the PR head branch; the persisted credential pushes the independent author's test commit (`push_with_retry.sh`) |
| C2 | `mutation-remediation.yml` `remediate` (`actions/checkout`, line 199) | `[self-hosted, macOS, codex-lovspor]` (the Mac mini, the **agent box**) | checks out the PR head branch before the Codex/Claude remediation agent runs. It never pushes: its work goes to `remediate-verify` as an artifact |
| C3 | `mutation-remediation.yml` `remediate-verify` (`actions/checkout`, line 505) | `ubuntu-latest` (hosted) | checks out the PR head branch and pushes the remediation commit |
| C4 | `token-expiry.yml` `push-token` | `ubuntu-latest` (hosted) | asks the API about the token itself (monitoring only) |
| C5 | `pr-pipeline.yml` `codex-tests-report` (line 1328) | hosted | names the secret in the credential diagnosis; never reads it |

All PR comments, labels and API reads in C1–C3 use the per-run `GITHUB_TOKEN`:
every step that calls `gh` or `pr_sticky_comment.sh` sets
`GH_TOKEN: ${{ secrets.GITHUB_TOKEN }}` (checked by parsing both workflows on
2026-12-10). So the PAT is used for **git only**: fetch and push of PR head
branches.

**Finding about C2:** that checkout has no `persist-credentials: false`, so the
PAT is written into the workspace's git config on the agent box, in the job
where the agent runs. `docs/agentic-ci.md` says the token "is **not** checked
out on the agent box". That holds for `codex-author`, not for `remediate`.
This is tracked as #1252 and fixed in PR #1253, because it needs no App: C2
never pushes, so it needs no write credential at all. The exposure was latent:
in the last 300 runs (back to 2026-12-02) that checkout ran 0 times.

## 3. Why a push token at all

A push made with `GITHUB_TOKEN` does not start new workflow runs. The
independent author's commit has to start a fresh PR Pipeline on the new head
(the `follow-up` job waits for exactly that, #798), so the push must come from
another identity. A GitHub App installation token does trigger workflows, so it
can take the PAT's place.

## 4. Minimum permissions

| Permission | Needed | Why |
|---|---|---|
| Contents: Read and write | yes | fetch and push the PR head branch (C1, C3) |
| Metadata: Read | yes (mandatory for every App) | |
| Pull requests | **no** | no `gh` or API call uses the PAT (section 2). `docs/agentic-ci.md` documents the PAT with Pull requests RW, which nothing uses |
| Workflows | **no**, and must not be granted | the scope guards allow the agents to change `tests/` only. Without Workflows permission, GitHub refuses a push that touches `.github/workflows/`, which is a second, independent barrier |
| Administration, Issues, Actions, Secrets | no | |

Installation: **`bartoszkobylinski/lovspor` only.** Each run also narrows its
token when it is minted (`actions/create-github-app-token` with
`repositories: lovspor` and `permission-contents: write`), so a token can never
carry more than one run needs. It lives for one hour.

## 5. Existing identities and trust boundaries

The repository has **no GitHub App in production use**. Designed or existing
identities (sources: `docs/forarbeider-fc10-owner-checklist.md`,
`docs/forarbeider-ar7-provisioning.md`,
`docs/forarbeider-m9-witness-provisioning.md`,
`docs/proposals/forarbeider-owner-decisions.md`):

| Identity | Kind | Scope | Can it serve as the CI push identity? |
|---|---|---|---|
| Runner (path-A publisher) | App, designed | Contents write on `lovverk-forarbeider` | **No.** It is the publisher. "CI publishes. Rejected" (`forarbeider-owner-decisions.md:167`), and "an App never serves two roles" (`forarbeider-fc10-owner-checklist.md:11`) |
| Reader | App, designed | read-only | No: read-only by contract |
| Observer | App, designed | Administration (GET only) | No: it "never shares the runner's host, user, filesystem, environment, CI secrets or GitHub App" (`forarbeider-full-corpus-architecture.md:1822`) |
| Witness | App, designed | `lovspor-witness-pins` only | No: single-purpose; "never together with the owner or bot role" (`forarbeider-m9-witness-provisioning.md:51`) |
| Auditor | fine-grained PAT, designed | read-only | No: kept separate from every App |
| `lovspor-ar7c4b-probe-20261201` | App, disposable probe | metadata on throwaway repos | No: a test identity, due for deletion |
| `LOVVERK_DEPLOY_KEY`, `LOVVERK_SEAL_SIGNING_KEY` | SSH keys | corpus publication and seal | No: publication identities |

**Proposal: a new, dedicated App**, name for the owner to choose (for example
`lovspor-ci-push`), that:

- is installed on `lovspor` only, never on `lovverk`, `lovverk-forarbeider` or
  `lovspor-witness-pins`;
- is never a bypass actor on any ruleset, including `main-branch-protection`.
  It pushes to PR head branches only, and `main` stays the owner's;
- has its own private key, shared with no other identity;
- is minted only on GitHub-hosted runners, never on the self-hosted agent box.

**A boundary question for the owner.** `forarbeider-fc10-owner-checklist.md:10`
says that no private key "enters a repository, an issue, a PR, CI or a chat
log". That rule is written for the forarbeider identities, but an App's private
key stored as an Actions secret is literally a key in CI. The PAT is already a
secret in CI, so the exposure class does not change. But the owner should
decide explicitly that the CI push identity is outside that rule's scope, or
that it stays a PAT (with an expiry date, watched by #1250).

## 6. What changes in the workflows (after the owner creates the App)

1. Repository variable `LOVSPOR_CI_APP_ID` (not a secret) and secret
   `LOVSPOR_CI_APP_PRIVATE_KEY`, both created by the owner, by hand. No agent
   ever sees the key.
2. C1 and C3: one step before the checkout, using
   `actions/create-github-app-token` pinned by commit SHA, with
   `repositories: lovspor` and `permission-contents: write`. The checkout uses
   `steps.<id>.outputs.token` instead of the PAT.
3. C2: no write credential at all. That is PR #1253, which ships before and
   independently of the App.
4. C4: monitor the App instead of a PAT. Mint a token and make one API call;
   failure opens an `invalid` alert (#1250 keeps one issue per kind). An App
   key does not expire, so the expiry stages go quiet. Rejected or revoked
   still alerts.
5. C5: name the App's secret in the credential diagnosis.
6. Docs: `docs/agentic-ci.md` (push-token paragraph), `token-expiry.yml`
   header, and `docs/LOVSPOR_AGENTIC_CI_IMPLEMENTATION.md:303`, which already
   names an App as the eventual target.

## 7. Migration

0. Now, optionally: the owner gives the recovered PAT an expiry date (for
   example 60 days), so the #1250 alerts cover the time until the migration.
1. Owner decisions (section 10).
2. The owner creates the App with exactly the permissions in section 4, installs
   it on `lovspor` only, and stores the variable and the secret. The owner does
   this by hand; no tool does it.
3. One PR switches C1, C3, C4 and C5 to the App token. The PAT stays in place
   and valid as the rollback path.
4. Verification (section 8) on that PR and on the next two ready PRs.
5. After two weeks without a credential failure: the owner revokes the PAT at
   github.com/settings/personal-access-tokens, then a PR removes every
   reference, then the owner deletes the secret
   (`gh secret delete LOVSPOR_CI_PUSH_TOKEN --repo bartoszkobylinski/lovspor`).

## 8. Verification

- **The push starts the pipeline:** on a ready PR where the author writes a test,
  the commit appears on the head and a new PR Pipeline run starts on it. The
  `follow-up` job ends green, which proves the trigger (#798).
- **Identity:** the push event names the App's bot account, not the owner, in
  `gh api repos/bartoszkobylinski/lovspor/events`.
- **Least privilege:** the mint step's token cannot write outside `lovspor`. A
  push that changes `.github/workflows/` is refused (needs Workflows
  permission). Run it once, deliberately, on a throwaway branch and record the
  refusal.
- **No key on the agent box:** neither the variable nor the secret appears in any
  job with `runs-on: [self-hosted, ...]`. A unit test over the workflow YAML
  enforces this, like the existing `persist-credentials` tests.
- **Monitoring:** `gh workflow run token-expiry.yml` passes. With the key
  removed from a copy of the workflow on a branch, the run opens an `invalid`
  issue.

## 9. Rollback

- Up to step 5: revert the switch PR. C1 and C3 use the PAT again, which was
  never revoked. No secret has to change.
- After step 5, the PAT is revoked: the owner issues a new fine-grained PAT
  (Contents RW, `lovspor` only, with an expiry date), stores it under the old
  secret name, then reverts the switch PR.
- If the App key leaks: the owner revokes the key in the App's settings and
  generates a new one. Tokens already minted lapse within an hour.

## 10. Owner decisions needed

1. Replace the PAT with an App at all, or keep a PAT with an expiry date and the
   #1250 alerts?
2. If an App: the CI push identity is outside the scope of
   `forarbeider-fc10-owner-checklist.md:10` (key as an Actions secret). Yes or no?
3. The App's name.
4. Optional, now: give the recovered PAT an expiry date (step 0).

Separately, and needing no decision beyond the merge: the C2 fix (no PAT on the
agent box), PR #1253.

## 11. Owner decision (2026-12-10, #1254)

1. A dedicated GitHub App, named `lovspor-ci-push`.
2. Its private key may be stored as an Actions secret. **This exception applies
   only to the CI push identity.** Every Forarbeider credential isolation rule,
   `forarbeider-fc10-owner-checklist.md:10` included, stays as written.
3. Contents read and write, Metadata read, nothing else. Installed on `lovspor`
   only. No ruleset bypass.
4. The private key and the installation token never reach a self-hosted agent
   host. On hosted runners the write token is minted directly before the push,
   not before the tests or the agent's code run.
5. The key is rotated every 90 days, with alerts that do not depend on the key.
6. The PAT stays as the rollback path, and is revoked after a successful
   migration and two weeks of observation.
7. No change to Forarbeider production gates, publication identities or the M14
   contracts.

## 12. Review before merge (2026-12-10, #1266)

The owner's review of #1266 at `54a10494` accepted the identity, permissions,
rotation, monitoring and rollback design, and required four changes before merge:

1. **Runner isolation, not step isolation.** Minting in the step after the tests
   still left the token on a runner where the agent's code and the code under test
   had run. The push now has its own job on a fresh hosted runner. It receives the
   round as a git bundle, verifies it with helpers from the workflow's own tree, and
   only then mints and pushes: `docs/ci-push-app.md`, "Trust boundary".
2. **Two revocations.** The push step revokes the token as it ends, and the action's
   own post-job revocation stays on as the fallback: "Revocation and cancellation".
3. **Provisioning order.** The key and the rotation date go in first, then the
   installation, the permissions and the rulesets are checked, then the key is
   validated by a manual `token-expiry.yml` run that names the Client ID as an input.
   `LOVSPOR_CI_APP_CLIENT_ID` is set last, as the activation switch.
4. **The PAT fallback, same isolation.** The PAT is read only by the push jobs
   (and by its own `push-token` check), never by a job that runs the agent's code. A
   unit test pins the set of jobs that can read either credential.

Cost: two jobs and one helper script, no change to the test evidence the
rounds produce. The existing artifacts stay as they were: `agent-tests-*`,
`codex-shard-*`, `codex-tests-*` and `agent-work-*`. So do the
`follow-up`/`ready` semantics. The added wall time is one hosted job of about a
minute, on rounds that push.
