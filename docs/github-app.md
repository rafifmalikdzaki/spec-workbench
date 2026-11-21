# GitHub sign-off

The [GitHub profile](containers.md#github-app) packages the webhook service
and routes it through the team stack's HTTPS proxy.

Deploy one `spec-github` service for the pilot. Install the `github` extra.
Set `GITHUB_APP_ID`, `GITHUB_APP_PRIVATE_KEY_FILE`, `GITHUB_WEBHOOK_SECRET`, and
`SPEC_GITHUB_REPOSITORIES` as a comma-separated list of approved repositories.
Expose the loopback listener through an HTTPS reverse proxy at
`/github/webhook`. The default local port is 8791.

Register a GitHub App with repository Contents read, Pull requests read, and
Checks write. Subscribe to Push, Pull request and Pull request review.
Install it only on the pilot repository. Configure real design lead, owner,
and backup handles before enabling enforcement. `assign-review-backup` in
the framework's seed is an unassigned pilot slot.

The App reads the impact from the PR merge base to its head, uses owner
assignments on the protected target, and publishes `research-design` on the
head. Use one open PR per head commit. Reviewers include the exact
`Design-impact: <digest>` line from the check in a native Approve review.
Only the latest decisive review for the current head and digest counts.
The check fails for a missing impact disposition, unavailable required
evidence, or an absent owner approval.

Test an affected PR, a new push, a dismissed approval, and an owner change
before adding `research-design` from this App as a required status check.
Require branches to be up to date and enable stale approval dismissal.
The local workbench never posts a review or merges a PR.

Webhook delivery is acknowledged after it enters the in-memory queue.
Run a single instance during the pilot. After an interrupted delivery,
redeliver it from the GitHub App's deliveries page. Check the service log
for evaluation failures and confirm the check for the current head before
relying on it.
