# GitHub publication

[Documentation](../README.md) · [Security and operations](../README.md#security-and-operations)

## Read-only tracking

ResolveFlow's admin watch command accepts the run ID of an existing
published record. The configured publisher must be the acting admin. A
worker with explicit remote access reads the fixed repository, branch,
commit and PR using the existing adapter. Only controlled HTTP responses
were tested. No actual GitHub poll, draft, comment, merge or deployment
occurred. Check [limitations and evidence](../evaluation/OWNERSHIP_EVALUATION.md)
before relying on observed review or check counts.

## Verified boundary

Creation requires a response identifying an open draft with the approved
base commit, head, repository and branch. Reconciliation and status also
reject base drift. A lost response followed by process interruption left
a durable reservation. The next attempt remained read-only. The
[controlled checks](../evaluation/ENGINEERING_EVALUATION.md) used no external token.
An actual draft, human decision and remote read-back remain outstanding.

The default is local preview. The model has no GitHub tools or credentials. No remote repository is preapproved. Only a dedicated CollectCRM export is supported. Never point the adapter at the ResolveOS repository.

## Operator configuration

Set process environment variables on the trusted operator host. The API and reviewer need matching non-secret destination settings. Only the publication process needs the credential. Keep GitHub secrets out of source, workspace mounts, prompts and command arguments.

| Variable suffix after RESOLVEOS_GITHUB_ | Meaning |
| --- | --- |
| ENABLED, DRY_RUN | Defaults false and true. Remote operation requires true and false respectively. A preview approval cannot be upgraded into remote approval. |
| ORGANIZATION, PUBLISHER | Exact ResolveOS organization and current engineer or administrator user UUID |
| OWNER, REPOSITORY | Dedicated approved GitHub target with ordinary names |
| BASE, REVISION | Simple base branch name, default main, and exact 40-character lowercase commit SHA |
| PREFIX | One controlled branch segment, default resolveos |
| TOKEN | Short-lived GitHub App installation token or fine-grained credential limited to the target |
| TIMEOUT, RETRIES | Per-request seconds from 1 to 30, default 10. Zero to two GET retries, default zero. Writes are never retried automatically. |

Use repository Contents read/write for the [Git trees](https://docs.github.com/en/rest/git/trees), [Git commits](https://docs.github.com/en/rest/git/commits) and [Git references](https://docs.github.com/en/rest/git/refs) operations. Grant Pull requests read/write for [draft creation and lookup](https://docs.github.com/en/rest/pulls/pulls) and [review retrieval](https://docs.github.com/en/rest/pulls/reviews). Checks read is optional for [check runs](https://docs.github.com/en/rest/checks/runs). Use the trusted automation account behind the token. GitHub supplies the authenticated commit identity. Do not grant administration, workflow, organization or deployment access.

## Approval and recovery

1. Review the exact source changes and public text, including business wording and risks. The independent reviewer and model safety assessment confer no publication authority. A human must approve the patch-bound interrupt after verification. Reject sensitive material even if automated screening misses it.
2. The [operator CLI](../engineering/REPAIR_WORKFLOW.md) rechecks identity, issue and memory versions, current registered source, patch, workspace, receipt, assessment and target. The server commits PUBLISHING before I/O. It contacts only api.github.com over HTTPS, disables redirects and environment proxies, and bounds response size and overall wait.
3. The base ref must equal the pinned SHA. Every regular file in the recursive remote tree must match the exported UTF-8 LF blob hashes. Extra files, symlinks, executable modes, submodules and truncated trees fail closed. The adapter creates a tree using changed approved files alone, a single-parent commit and a new branch named PREFIX/fix-ISSUEHEX-ATTEMPTHEX. It never updates an existing ref.
4. Before opening a draft it rechecks the base and head. A matching response must identify the expected repository, branch, commit, base, number and canonical URL. An ambiguous outcome stays UNKNOWN_OUTCOME. Reissuing publish after a reservation performs read-only reconciliation, including closed pulls. A matching existing PR can be recovered. Branch-only, mismatched, missing or ambiguous state requires manual inspection. There is no automatic cleanup of external refs or dangling Git objects.
5. pr-status retrieves pull state, draft and merge flags, up to 100 attributed review events with commit currency, and available checks. It preserves formal states including changes requested. Comments do not grant approval. Check access failures are reported. Review history is not a branch protection decision.

A remote change may race the final request. GitHub and PostgreSQL do not share a transaction. The adapter never force pushes, merges, deploys or closes a ResolveOS issue. HTTP fixture tests cover request construction and lost responses. No real remote write or review was observed during the engineering evaluation.
