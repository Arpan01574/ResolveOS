# Browser evaluation

[Documentation](../README.md) · [Evaluation](../README.md#evaluation) · [Results](../FINAL_EVALUATION.md)

The recorded browser suite exercised 12 journeys on Windows using Chrome and Playwright. Run the [browser checks](../guides/INSTALLATION.md#verification) on disposable preview data. The studio instance supplies the [recorded demonstrations](../guides/EVALUATION_GUIDE.md).

The [operator](../../evaluation_fixtures/ui/operator.py) created fresh, independent preview and studio databases. Each ran Alembic to 0007 and used the restricted role for the served application. The test operator alone creates fixture history. The running UI uses the API. Linux Docker containers executed the protected engineering work. Both instances produced a reproduced baseline, failed incomplete attempt and verified correction, followed by WAITING_FOR_REVIEW. Both retained the original CRM snapshot. Decisions and repair candidates were controlled fixture inputs. The evening calling example also used two real registered tools under controlled decisions and ended in a handoff with the intentional restriction recorded. No inference campaign was started.

## Demonstrations

The [current recordings](../guides/EVALUATION_GUIDE.md) use Chrome and synthetic accounts. The walkthrough reads the stored engineering and product results. The intake clip creates a report in preview, enrolls an engineer with a reason, then opens the same issue in the engineer’s session. Neither clip dispatches model calls. The [launcher](../../app.py) also supports manual login and separate role windows.

These results combine the [browser exercises](../../evaluation_fixtures/ui/browser.py), [capture and measurement runs](../../evaluation_fixtures/ui/visual.py), additional local Chrome probes and [integration checks](../../tests/ui). Mutations ran on preview. The cases were executed individually during development and repeated after relevant fixes. Studio preserves the original decisions for demonstration.

|Journey|Observed result|
|---|---|
|A · Authentication|Valid admin sign-in loaded Northstar Collections and the actual role. Invalid credentials were rejected. Direct guest navigation returned to login. Sign-out removed protected access and left the independent admin profile usable.|
|B · Submission|A missing description prompted correction. A double activation created one matching report. Inert HTML and a link-like string remained text. Enter sent a multiline message after Shift+Enter. Search reopened the persisted report. An external message preserved an unsent draft and the reading position at 80 px. Jump to latest reached the end.|
|C · Clarification|The admin replied to a persisted reporting-period question. A refresh showed the answer exactly once and removed the pending form. An API replay returned 409 without an extra model call.|
|D · Engineering|Staff inspected attempts, evidence, diff and review. Requester and stakeholder lacked technical navigation. A requester approval against the actual pending patch returned 403 and left it pending. A staff request for tests on preview retired the review controls.|
|E · Requirements|The browser rendered the structured pilot, comparisons, success measures, alternatives and tickets. The recorded CRM observation has a 64,996-second baseline. The 61,746.2-second target is proposed planning data, with no observed savings claim.|
|F · Conflict and review|An admin selected assigned-only scope and supplied a replacement requirement and reason. Revision 2 retained the historical positions. Separate tabs submitted different decisions against one pending pilot. Approval persisted. The stale rejection failed and did not replace the decision.|
|G · Ownership|The engineer inspected the dependency, blocked test ticket, inbox and follow-up. Marking one notice read reduced the unread set. A versioned begin command advanced the prerequisite to in progress.|
|H · Validation|The requester submitted Resolved. The backend returned closure eligibility. The admin closed the case and the reporter reopened it with evidence. Cycle 2 appeared.|
|I · Inference disabled|The demo explicitly disables inference and remote dispatch. Intake, memory search, tracking and decisions all operated in that state. No quota or ledger change was needed.|
|J · Role isolation|Four separate browser contexts checked requester, stakeholder, engineer and admin surfaces. Operations was denied to an engineer. Only the explicitly disclosed stakeholder pilot showed a review action. Tests also check peers, another organisation, revoked membership and expiry.|
|K · Responsive design|The drawer opened and Escape dismissed it. The mobile approval confirmation fit and closed on Escape. Code scrolled internally. The tablet comparison survived a live resize. The capture check rejected any document wider than its viewport.|
|L · Theme|An actual menu interaction switched to dark mode. Following links retained it. Both palettes were captured for all principal pages. Light mode also returned through the menu.|

## Responsive layout and accessibility

The browser harness captured 50 views across 1440 × 900, 1920 × 1080, 1280 × 800, 768 × 1024 and 390 × 844 viewports. The [product tour](../../README.md#product-tour) includes selected examples. The [coverage map](UI_COVERAGE.md) describes the corresponding permission and error states.

Login Tab order advanced from email to password. Enter, Shift+Enter, Escape, mobile dialog reachability, keyboard-focusable scroll areas and the inspector toggle were exercised. Capture contexts requested reduced motion. A luminance check on declared colours measured light and dark document text at 16.43 and 15.21 to one, links at 6.79 and 7.77, muted text on the rail at 4.64 and 8.00 and white primary-button text at 6.58. These spot checks do not certify every widget or state. No screen-reader certification, physical device test or multi-browser claim is made.

## Limits

Frame tests include mismatched client IDs. Invalid logout nonce and mismatched origin both returned 403 in real browser-side HTTP probes. Some Windows connection shutdowns during rapid automated navigation logged a Proactor connection-reset callback. No failed journey was attributed to that callback. Websocket reconnect after an extended service outage, every workflow permutation, a multi-membership UI switch, sustained concurrency and assistive technology remain unverified. The synthetic knowledge query showed partial semantic coverage and labelled degraded retrieval. The admin dashboard reports native probes as required when only configuration is known.
