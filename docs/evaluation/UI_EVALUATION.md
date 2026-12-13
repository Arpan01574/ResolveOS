# Local interface evaluation

## Closing run

[Current screenshots](../assets/screenshots) include the exact dashboard report, owner assignment, disabled-provider inspector and the controlled examples. On a fresh synthetic preview at 8a1e913 Chrome 158 exercised A–L. Admin, reporter, stakeholder and engineer authentication in the exercise took 1,497, 1,208, 2,003 and 1,346 ms. Fifty captures covered five viewport sizes. The light and dark comparison views took 918 and 999 ms under concurrent local tests. The browser confirmed single answer persistence, competing decision rejection, permission boundaries and reopening. These times have no production service-level interpretation.

## Integrated browser checks

A clean local preview ran the A–J exercises including creation, persisted answers, authorization, stale decisions, closure and reopening. K–L used the original studio for role and presentation checks. Reviewed 50 Chrome captures across five viewport sizes. [Selected screenshots](../assets/screenshots) exclude sign-in details. The [silent recording](../assets/demo/ResolveOS-demo.webm) follows the studio's controlled history. The mutating tests ran separately.

Final capture time was 31.562 seconds. The two login-to-overview observations were 441 and 380 ms. Navigation to visible content measured 117–888 ms, including PRD at 395/280 ms and diff at 392/272 ms. These measurements include local machine load. The ResolveBench page distinguishes the reviewed controlled aggregate from protected execution and pending live work. [Measured results](../results/integrated.json) retain per-run context. No hosted browser CI, other browser engine or formal accessibility audit was performed.

## Reference browser run

Windows · Chrome 158.0.8127.109 · Playwright 1.66.0 · NiceGUI 3.19.0

The [operator](../../evaluation_fixtures/ui/operator.py) created fresh, independent preview and studio databases. Each ran Alembic to 0007 and used the restricted role for the served application. The test operator alone creates fixture history. The running UI uses the API. Linux Docker containers executed the protected engineering work. Both instances produced a reproduced baseline, failed incomplete attempt and verified correction, followed by WAITING_FOR_REVIEW. Both retained the original CRM snapshot. Decisions and repair candidates were controlled fixture inputs. The evening calling example also used two real registered tools under controlled decisions and ended in a handoff with the intentional restriction recorded. No inference campaign was started.

## Demonstrations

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
|I · Exhausted campaign|The demo explicitly disables inference and remote dispatch. Intake, memory search, tracking and decisions all operated in that state. No quota or ledger change was needed.|
|J · Role isolation|Four separate browser contexts checked requester, stakeholder, engineer and admin surfaces. Operations was denied to an engineer. Only the explicitly disclosed stakeholder pilot showed a review action. Tests also check peers, another organisation, revoked membership and expiry.|
|K · Responsive design|The drawer opened and Escape dismissed it. The mobile approval confirmation fit and closed on Escape. Code scrolled internally. The tablet comparison survived a live resize. The capture check rejected any document wider than its viewport.|
|L · Theme|An actual menu interaction switched to dark mode. Following links retained it. Both palettes were captured for all principal pages. Light mode also returned through the menu.|

## Screenshot evidence

The original 50-view matrix is listed below. The browser harness writes to the ignored `.local-tools/ui/screens/` directory. The [curated gallery](../assets/screenshots) combines selected captures with follow-up sessions.

|Dimensions|Inventory|
|---|---|
|1440 × 900|Each of login, overview, issues, workspace, timeline, policy, engineering, diff, failed, prd, comparison, conflict, approvals, tracking, notifications, knowledge, operations, evaluations and new has a plain .png and a dark- prefixed .png.|
|1920 × 1080|wide-diff.png|
|1280 × 800|laptop.png|
|768 × 1024|tablet.png|
|390 × 844|mobile-login.png, mobile-overview.png, mobile-workspace.png, mobile-prd.png, mobile-approval.png, mobile-notifications.png, mobile-menu.png, mobile-comparison.png and mobile-diff.png|

[Sign in](../assets/screenshots/login.png) · [Phone overview](../assets/screenshots/mobile-overview.png)

![Authenticated overview of synthetic issues](../assets/screenshots/overview.png)

![Dark conversation with a genuine pending question](../assets/screenshots/clarification.png)

## Review and refinements

Images were inspected in individual browser captures and grouped contact sheets. The initial account initials had poor contrast. A quiet admin inbox left the activity column empty. It now uses labelled visible issue updates when no notices are available. The original narrow-width selector collided with the Quasar body class and hid the page. Renaming it restored phone navigation. Clipped tabs became a two-row grid, the counter gained dark-theme contrast, diff width is constrained to the viewer and the long digest is expandable. A further review identified overlapping textarea labels and hints. Stacked labels fixed both forms. The captures were refreshed and the corrected intake and composer inspected again.

Login Tab order advanced from email to password. Enter, Shift+Enter, Escape, mobile dialog reachability, keyboard-focusable scroll areas and the inspector toggle were exercised. Capture contexts requested reduced motion. A luminance check on declared colours measured light and dark document text at 16.43 and 15.21 to one, links at 6.79 and 7.77, muted text on the rail at 4.64 and 8.00 and white primary-button text at 6.58. These spot checks do not certify every widget or state. No screen-reader certification, physical device test or multi-browser claim is made.

## Design review

This is a developer review based on the running application and the browser checks above. The weights set review priorities. There was no independent user study or numerical quality score.

|Dimension and weight|Strength|Observation and correction|Limit still open|
|---|---|---|---|
|Visual identity · 15|Local mark, paired palettes and a common type scale|Low-contrast initials and overlapping hints led to stronger foregrounds and stacked labels|Other system font fallbacks were not inspected|
|Navigation · 15|A visible New issue action, role-specific links and issue tabs|A framework class hid the phone view. A distinct selector, drawer and tab grid restored navigation|Switching between memberships needs a browser trial|
|Conversation · 15|A persistent answer form, evidence and an explicit policy disposition|Reconciliation disrupted draft and scroll state. Updating the feed separately preserved both|History and run visibility are deliberately bounded|
|Backend integration · 20|Persisted reports, exact decisions and a real closure cycle|The initial socket check blocked a required asset. Narrow path matching and a same-origin login fallback restored access|No new live decisions are dispatched|
|Engineering and product · 15|Receipts, line numbers, revision deltas and attributed positions|An oversized digest and missing revision field affected review. The digest now expands and the revision projection renders|Real independent review and publication are outstanding|
|Responsive layout · 8|Review dialogs and documents fit the tested viewports|The diff and tabs were too wide. Source now scrolls locally and tabs wrap|Emulation only on small devices|
|Accessibility · 5|Keyboard actions, reduced motion and text status labels|Muted elements were difficult to read. Foregrounds were adjusted and spot-checked|Screen-reader use and all focus paths remain untested|
|Loading and feedback · 7|Skeletons, action confirmations, stale warnings and retry guidance|A quiet inbox left the overview sparse. It now falls back to visibly labelled issue activity|Extended outages and reconnect behaviour need more testing|

## Local performance

A fresh Chrome context followed the root redirect to the sign-in page. Browser navigation reported load completion at 106.7 ms and the password field was visible to automation within 141 ms of opening the root. These measurements exclude starting Chrome itself.

The first complete studio timing pass after the input refinement measured milliseconds from navigation to named content visible. Each is a single observation without an artificial delay in the measured interval. Authentication through the visible overview took 554 ms for the admin and 365 ms for the engineer. Network, browser warmup and concurrent work affect these results.

|View|Light ms|Dark ms|
|---|---:|---:|
|Overview|170|179|
|Issues|161|129|
|Conversation|248|172|
|Timeline|251|154|
|Engineering|281|268|
|Verified diff|278|265|
|Failed attempt|295|275|
|PRD|272|261|
|Comparison|371|389|
|Approvals|375|278|
|Tracking|276|269|
|Operations|251|248|

A later capture, including the policy case, overlapped a full regression run. Admin and engineer login through overview measured 1,314 and 1,240 ms. Visible content took 275–1,094 ms across the timed routes. The policy conversation took 410 and 841 ms, the verified diff 1,011 and 1,093 ms, and the PRD 1,020 and 991 ms in light and dark respectively. These are two local samples under different conditions. They do not establish a throughput guarantee or isolate the cause of the difference.

Following the last copy correction, a repeat across both themes checked the recorded tool-use count and search result label. Admin and engineer login took 437 and 443 ms. Timed navigation ranged from 140 to 402 ms. Light and dark conversation measured 273 and 269 ms, the PRD 268 and 279 ms, and the verified diff 293 and 259 ms.

With 125 synthetic reports visible to one peer, a 12-row issue page appeared in 284 ms. Page 2 also had 12 rows. Twelve authenticated index reads measured 11.4 ms minimum, 12.45 ms median and 15.9 ms maximum. The process counter increased by 14 scoped requests during 36.5 seconds of one idle foreground conversation, excluding the measuring request. This includes three four-read refreshes and two inbox checks. The operator sample is small and local.

## Regression and limits

The final combined run passed **462 tests in 363.86 seconds** with zero skips or unexpected failures. This includes the previous 447, seven new integration checks and eight optional component checks. The repository discovery run passed 454 in 288.65 seconds and a focused rerun passed all 15 in 7.46 seconds. Counts overlap. No tests were disabled. After the final count-label edit, the 15 focused tests passed again in 6.34 seconds with a writable ignored cache. This resolved a local pytest cache warning. Both Chrome theme runs, Ruff, formatting and strict typing also passed after that edit. Test discovery initially collided with a sandbox module name. Packaging the UI tests resolved it. A strict host policy originally rejected a null login origin and a broad transport path test accidentally blocked the Socket.IO asset. Same-origin referrers and a precise transport-path check fixed these without relaxing origin validation. A missing revision key caused a product rendering exception and was corrected. Test-harness errors included a trailing slash on a non-redirecting route, browser context reuse and a 429 during rapid repeated logins. The harness was fixed and the rate window respected.

Frame tests include mismatched client IDs. Invalid logout nonce and mismatched origin both returned 403 in real browser-side HTTP probes. Private credentials are never placed in screenshots or commits. Some Windows connection shutdowns during rapid automated navigation logged a Proactor connection-reset callback. No failed journey was attributed to that callback. Websocket reconnect after an extended service outage, every workflow permutation, a multi-membership UI switch, sustained concurrency and assistive technology remain unverified. The synthetic knowledge query showed partial semantic coverage and labelled degraded retrieval. The admin dashboard reports native probes as required when only configuration is known.
