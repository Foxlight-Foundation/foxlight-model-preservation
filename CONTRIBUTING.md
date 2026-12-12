# Contributing

Contributions are made under the [Apache License 2.0](LICENSE): as its
section 5 provides, anything you submit is licensed on the same terms, and you
keep your copyright. Project governance and trademark use are
described in [GOVERNANCE.md](GOVERNANCE.md) and [TRADEMARKS.md](TRADEMARKS.md).

## Development

Use Python 3.11+ on Linux or macOS. Install with `uv sync --dev`, then run:

```sh
uv run ruff check
uv run ruff format --check
uv run basedpyright
uv run pytest
uv build
```

Transport adapters must preserve exact signed identity, independent trust,
receive-only defaults, endpoint policy and cumulative resource bounds. Keep
locations outside manifests. Add adversarial and interruption tests for behavioral
changes. Keep the verifier independent of inference runtimes and hosted accounts.

Third-party implementations can consume the protocol, JSON schemas and public
conformance vector. Run `tests/test_conformance.py` against the retained vector;
its signing key is intentionally not retained. Synthetic negative fixtures are
created by tests. New schemas/domains need an explicit compatibility decision.

Do not commit weights, credentials, private signing keys, operator inventories or
private planning. Use exact-revision recipes for redistributable sample models;
retain all required notices and distinguish an owner capture from upstream or
registry verification. Review is through ready pull requests. Security concerns
follow [SECURITY.md](SECURITY.md).

## Pull request review loop

Open a branch as a ready pull request once local validation passes. Keep
credentials, machine names, addresses, private paths and operator data out of
descriptions, logs and review replies. Report the behavior tested, the result
and any limits of the evidence.

1. **Inspect the current revision.** Check the head and base commits,
   merge conflicts, review decisions, conversation comments, inline review
   threads and checks. Include unresolved threads on earlier revisions.
2. **Triage each finding** with the [severity rubric](#review-severity).
   For levels 1–2, explain the rating and why no change is needed. For level
   3, explain the deferral and record useful follow-up unless a maintainer
   requested the fix here. Reply before resolving each thread.
3. **Fix levels 4–5** with the smallest correct change. Add regression
   coverage for correctness fixes. Run focused tests and the
   [development checks](#development) before committing. Push the fix,
   reply with the change and validation evidence, then resolve the thread.
4. **Keep watching.** Investigate failed jobs and rerun transient failures
   after identifying the cause. Recheck reviews and checks after each push
   and when checks finish. Repeat if a new comment, commit or conflict
   appears. Escalate ambiguous high-impact fixes, changes beyond the PR's
   scope or validation failures you cannot resolve. Leave blockers open.
5. **Verify before merge.** Confirm the current head is mergeable into the
   current base, all applicable checks passed, required reviews are satisfied
   and no unresolved threads remain, including declined suggestions. Check
   why a job was skipped. For example, a release-only publishing job can be
   skipped on a PR. A pending, cancelled or missing required check still blocks
   merge. If the base moved, recheck compatibility and repeat affected tests.
6. **Merge only with authorization.** Match the reviewed head commit at
   merge time. If it changed, restart the loop. Verify the merge on the
   target branch and follow its checks. Recheck each subsequent PR against
   the new base. A merge alone does not publish a release.

### Checking GitHub

From a checkout with GitHub CLI access, set `pr` to the pull request number.
Use the conversation and Files changed views to read comments. The checks
watcher alone cannot tell you whether review threads are resolved.

```sh
gh pr view "$pr" --comments
gh pr checks "$pr" --watch
gh pr view "$pr" --json state,isDraft,headRefOid,baseRefName,baseRefOid,mergeable,mergeStateStatus,reviewDecision,statusCheckRollup
gh api graphql --paginate -F owner='{owner}' -F repo='{repo}' -F number="$pr" -f query='
  query($owner: String!, $repo: String!, $number: Int!, $endCursor: String) {
    repository(owner: $owner, name: $repo) {
      pullRequest(number: $number) {
        reviewThreads(first: 100, after: $endCursor) {
          nodes { id path line isResolved isOutdated }
          pageInfo { hasNextPage endCursor }
        }
      }
    }
  }' --jq '.data.repository.pullRequest.reviewThreads.nodes[] | select(.isResolved == false)'
```

### Review severity

Score each actionable finding using the Foxlight rubric. Rate **likelihood**
and **impact** from 1 to 5 for normal use and consequences to users, operators
or data. Rate **triggerability** from 0 (common path) to 1 (specific setup)
or 2 (privileged or unusual conditions). Rate **complexity** from 0 (simple)
to 1 (some system knowledge) or 2 (rare timing or advanced setup).

An impact of 1 always yields severity 1. Otherwise use half of each likelihood
and impact rating, counting a rating of 1 as zero. Add the two contributions
and subtract `0.2 * complexity` to get `base`. Use `base` directly below 1.
Otherwise use `base ** (1 / (1 + 0.25 * triggerability))`. Compare the
unrounded score with the thresholds below.

| Score | Severity | Action |
| --- | --- | --- |
| Above 4.5 | 5 · Critical | Fix immediately. |
| Above 3.5 through 4.5 | 4 · High | Fix in this PR. |
| Above 2.5 through 3.5 | 3 · Medium | Defer with a rationale and follow-up. |
| Above 1.7 through 2.5 | 2 · Low | Explain and resolve. |
| Up to 1.7 | 1 · Informational | Explain and resolve. |
