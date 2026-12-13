# Reviewing ResolveOS

[Documentation](../README.md) · [Project overview](../../README.md)

Start with the [workflow requirements](../product/REQUIREMENTS.md) and [measured results](../FINAL_EVALUATION.md). The videos use synthetic records and controlled decisions. Screen layouts and counters reflect the sessions shown.

## Recorded demonstrations

Open [the player](../assets/demo/index.html) from the checkout or run `python app.py --videos`. All three captioned MP4s play locally. Each starts paused. Use the player controls for seeking and fullscreen, a chapter button to jump directly, or **Stop** to rewind. Starting one video pauses the others. A repository viewer may show source or a download link.

* [Product walkthrough · 1:05](../assets/demo/ResolveOS-demo.mp4) shows existing Studio records. The supplied edits and protected results come from the controlled Docker exercise. Opening a receipt does not rerun the evaluator.
* [Intake and assignment · 0:55](../assets/demo/ResolveOS-intake.mp4) follows a fresh synthetic report in a separate preview instance. The requester, administrator and engineer use independent sign-ins. The title and issue number stay the same.
* [Evidence, decisions and follow-up](../assets/demo/ResolveOS-advanced.mp4) follows several distinct issues in an isolated Studio copy. The answer and queue processing happened during capture. The earlier policy and delivery decisions came from controlled records.

## Video chapters

| Product walkthrough | What to inspect |
|---|---|
| 0:00 | The [review queue](../assets/screenshots/overview.png) leads to the original report. |
| 0:09 | The [engineering summary](../assets/screenshots/investigation.png) identifies the payment filter. |
| 0:14 | The [first edit](../assets/screenshots/failed.png) misses pending and refunded payments. |
| 0:23 | The [correction](../assets/screenshots/verified-diff.png) passes eight checks. Human review remains open. |
| 0:34 | Search for the separate [productivity request](../assets/screenshots/prd.png). Compare reuse with an AI draft. |
| 0:46 | Inspect the measurement plan, then [compare the two revisions](../assets/screenshots/revisions.png). |
| 0:58 | Follow the approved revision to a [dependent ticket](../assets/screenshots/tracking.png). |

| Intake and assignment | What to inspect |
|---|---|
| 0:00 | A requester enters a [title, period and two totals](../assets/screenshots/report.png). |
| 0:21 | The conversation saves the report with inference paused. |
| 0:25 | An administrator opens the same issue and selects the accountable engineer. |
| 0:36 | The administrator [records the reason](../assets/screenshots/owner.png) and confirms enrollment. |
| 0:49 | The engineer [reads the original report](../assets/screenshots/assigned.png) under the newly assigned account. |

| Evidence and follow-up | What to inspect |
|---|---|
| Clarification | The saved answer survives a page reload with model replies paused. |
| Policy | The recorded calling restriction has two citations and a handoff for review. |
| Conflict | The two access scopes block approval. The reviewer previews a revision and cancels. |
| Knowledge | Keyword search distinguishes an approved handbook entry from an unverified request for AI. |
| Validation and requester | The staff check passed. The requester can still report a partial fix or an inability to verify. No response is submitted. |
| Notifications | An engineer follows the reminder to the ticket blocked by its prerequisite. |
| Operations | After a local tracking and reminder worker runs, the successful job count increases from 57 to 59. |

For role permissions and mobile review, follow the [browser guide](BROWSER_GUIDE.md#explore-existing-decisions-without-changing-them) or open the [screenshot tour](../../README.md#product-tour).

## Explore the implementation

* Follow the [technical walkthrough](TECHNICAL_WALKTHROUGH.md) from an issue to its decision record.
* [Run the software checks](INSTALLATION.md#verification) and inspect the [protected evaluator](../../evaluation_fixtures/crm).
* Compare the [aggregate measurements](../results/summary.json) with the [limitations](../LIMITATIONS.md) before drawing conclusions about live automation.
