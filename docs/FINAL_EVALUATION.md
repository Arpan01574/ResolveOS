# ResolveBench final evaluation

[Latest regression](results/layout-regression.json) · [Latest Docker checks](results/layout-protected.json) · [Live outcome](#live-verifier-and-linked-recovery) · [Five cases](#five-mandatory-cases) · [Acceptance](evaluation/ACCEPTANCE.md)

## Repository layout verification

Revision `156817d` moves disposable tool caches into `.local-tools/cache/` and gives new sandboxes a private default under `.local-tools/artifacts/`. The [regression run](results/layout-regression.json) passed 502 tests in 320.843 seconds with zero failures or skips. Two new tests cover the fresh default, existing workspaces and explicit overrides.

The [Docker run](results/layout-protected.json) used the same application revision and fixture digest. Seven standalone and seven engineering executions reported clean resource removal. The isolation and timeout probes passed. Output was limited to 262,144 bytes per stream.

| Protected case | Original | Incomplete change | Reference change |
|---|---|---|---|
| Payment aggregation | 5 of 8 passed | 6 of 8 passed. Pending and refunded payments still counted. | 8 of 8 passed |
| Midnight cutoff | 5 of 6 passed | No partial edit evaluated | 6 of 6 passed |

All three controlled engineering workflows stopped at `WAITING_FOR_REVIEW`. The profiles made zero provider requests. The previous live investigation remains unresolved.

## Earlier regression and container checks

The earlier [software](results/regression.json) and [protected](results/protected.json) profiles ran against application revision `588a045` during the documentation review. Neither profile sent a provider request. The runner recorded identical source inputs for the tests and unchanged protected expectations. The details below distinguish successful execution of a negative control from acceptance of an incorrect patch.

| Run | Outcome | Elapsed |
|---|---|---:|
| Software | 500 passed, no failures or skips | 282.703 s |
| Standalone Docker | Isolation passed. The timeout probe terminated as expected. Aggregation moved from 5/8 to 6/8 with the partial edit, then 8/8 with the reference. Midnight moved from 5/6 to 6/6. | 62.187 s |
| Protected engineering | Three controlled cases reached WAITING_FOR_REVIEW. Seven executions, including one reflection and a fresh candidate after failure. | 82.547 s |
| Output bound | 262,144 bytes per stream and clean teardown | 1.125 s |

All 14 execution receipts report clean resource removal. The engineering profile uses supplied reference edits. Its simulated spend fields are fixture inputs. The [live provider receipts](results/dashboard_linked_recovery.json) cover a separate investigation. The older 483-test and 477-test reports below remain historical observations.

## Live verifier and linked recovery

[Run receipts](results/dashboard_linked_recovery.json) · [Admin dashboard](assets/screenshots/dashboard_linked_recovery.png) · [Configuration](intelligence/LLM_CONFIGURATION.md#linked-investigation-recovery-and-independent-checks)

**Independent evidence controls passed. The issue remains unclassified.** We checked the two participating model budgets separately while protecting the entire 66-request, 120,576-unit engineering allocation. The full engineering preflight remains mandatory. All calls used the existing private Free credential and the shared ledger.

|Live step|Result|Provider requests|
|---|---|---:|
|Screening and supported claim|Prompt Guard screened the synthetic data. Qwen accepted a claim supported by the stated inventory.|2|
|Contradictory claim|Qwen strict mode returned HTTP 400 `json_validate_failed`. The JSON Object Mode retry supplied an explicit adverse finding that failed local acceptance as required.|2|
|First linked recovery|The recheck compared a per-request UUID. It stopped before inference. A new comparison established that only this transport field changed.|0|
|Corrected linked recovery|Both live CRM reads matched the prior evidence. Six screens passed. GPT-OSS 20B gave an ambiguous classification while selecting a tool. The gateway rejected it. The local daily guard refused the 120B fallback before transmission.|7|

The original issue and clarification were preserved. The dashboard recheck took 176.2 ms and the audit took 33.81 ms. The worker retained the two events and the old and new request IDs. Its first model reservation overwrote the tool counter, so the historical run summary still says zero. The two events are authoritative. The fix reloads spending after rechecks. The lookup schema and local validator now permit tool selection, a necessary question or escalation. These final changes have local coverage only. No terminal record was rewritten.

The 11 additional requests reserved 13,983 units. Reported usage was 5,058 input and 260 output tokens with one unknown response. Total provider request time was 4,016 ms. Paid fallback stayed disabled. No invoice was observed. The original campaign reached 24/80 requests and 44,445/250,000 units with 23 further recovery requests authorized. The second campaign reached 4/80 requests and 4,000/250,000 units. No additional campaign was started.

**Remaining blocker.** The owner view requires review of the terminal outcome. At the recorded checkpoint GPT-OSS 120B local daily capacity was 22,745 units against 32,000 required for engineering. Local capacity estimates cannot guarantee provider availability. No verified issue classification, specialist handoff, code-level diagnosis, model-authored patch, candidate Docker execution, independent patch review, human packet or subsequent scenario was produced. The successful verifier controls concern synthetic claims only.

The regression at `2283c0a` passed **500 tests with zero skips** in 274.516 seconds. This includes all 483 previous tests and 17 additional checks. Ruff, format, strict Mypy, lock, Compose, workflow lint and protected source comparisons passed. The refreshed admin page showed both the verifier result and ambiguous classification. Chrome verified desktop and mobile refresh and staff separation.

## Linked recovery preflight

Historical snapshot before the linked run above. Its balances are superseded.

[Measured state](results/dashboard_recovery_preflight.json) · [Admin dashboard](assets/screenshots/dashboard_recovery_preflight.png) · [Scope and controls](intelligence/LLM_CONFIGURATION.md#linked-investigation-recovery-and-independent-checks)

At preflight the original campaign had permission for 30 more requests on this same issue. The second campaign was limited to 80 requests and 250,000 reserved units for the focused verifier checks and engineering. Both use the same ledger. At this checkpoint the original campaign remained at 17 requests and 34,462 reserved units. The new campaign had zero calls. No live verifier result, recovered classification or original candidate exists at this checkpoint.

The combined preflight returned `daily_exhausted`. Local GPT-OSS 120B headroom was 22,745 units against 64,000 planned across both stages. Eligibility depends on a fresh check of the rolling limits. The engineer saw `review_check_required` for the original issue. The API, worker and driver matched after normalization of the enabled job set. Chrome verified the admin balance, refresh and staff separation.

At `3e92478`, **495 tests passed with zero skips** in 493.844 seconds. This includes the 483 previous tests and 12 new tests. An initial run passed 494 and hit a private artifact directory access error in the offline memory demonstration. A dedicated disposable artifact directory resolved it. The synthetic memory demonstration supplies no evidence of live Docker verification. Ruff, formatting, strict Mypy, lock, workflow, Compose and CRM baseline checks passed. Linux Docker 29.10.1 reported the CRM and PostgreSQL services healthy.

## Live dashboard investigation

[Live measurements](results/dashboard-investigation.json) · [Admin view after restart](assets/screenshots/dashboard-investigation.png) · [Quota reconciliation](intelligence/LLM_CONFIGURATION.md#groq-readiness-and-accounting)

**Escalated during evidence verification.** The original campaign passed preflight after reconciliation. The private key authenticated with HTTP 200. All five models were listed and four were used. The owner confirmed Free billing. The catalog returned no organization, project or limit headers. We kept a single usage pool and disabled paid fallback.

The assigned worker investigated “The collection dashboard is showing incorrect numbers.” GPT-OSS 120B asked for the affected metric, dates and population. The operator answered as a synthetic requester with the daily amount for all agents over one local reporting day in Asia/Kolkata. The worker resumed and executed two registered CRM tools. `dashboard` returned three transactions totalling ₹150,000. `audit` returned two settled transactions totalling ₹120,000 and one failed transaction for ₹30,000. These observations establish a discrepancy against settled receipts. No code-level cause was verified.

|Model|Role|Requests|Known input / output|Result|
|---|---|---:|---:|---|
|openai/gpt-oss-120b|Investigation|4|15,508 / 841|Validated|
|meta-llama/llama-prompt-guard-2-86m|Screening|9|338 / 0|Validated|
|openai/gpt-oss-safeguard-20b|Safety|1|348 / 85|Validated|
|qwen/qwen3.8-27b|Evidence verification|2|Unknown|HTTP 400 `json_validate_failed` twice|

Groq reported 16,194 input and 926 output tokens across 14 calls. Both rejected attempts retain all 3,208 reserved units. Model request time totalled 8,125 ms. The catalog check brought total requests to 17/80. Reservations reached 34,462/250,000. No fallback or invoice was observed. The verifier exhausted its one retry. No classification was committed, so no specialist handoff, candidate, protected candidate test, independent patch review or human approval packet exists. No other case started.

The verifier now explicitly limits supporting IDs to the cited subset, expands schema references and gives format guidance on retry. The rejected field is unknown. This change at `8d32f57` postdates the live run and has only local regression coverage. The software suite passed 483 tests in 322.312 seconds with zero skips, including the prior 477. Ruff, format, strict Mypy, lock, Compose, workflow and CRM baseline checks passed. Chrome confirmed the admin status after refresh at desktop and phone sizes.

**Gate at the end of that run.** Owner review of the escalation is required. After restart the same preflight returned `campaign_allocation`. At that point 63 requests and 215,538 units remained. Engineering alone required 66 requests and 120,576 units. GPT-OSS 120B had 22,745 of the 32,000 daily units needed. A rolling quota refresh cannot replenish campaign slots. Any further campaign requires separate authorization.

## Earlier preflight

The following snapshot predates reconciliation and live dispatch. Its unused balances are historical.

[Campaign measurements](results/dashboard-preflight.json) · [Operator configuration](intelligence/LLM_CONFIGURATION.md) · [Application path](guides/INSTALLATION.md)

**Blocked before inference.** The original Groq Free campaign was limited to 80 requests including screening, retries, safety and verification, and 250,000 reserved units. The software maxima are 80 and 450,000. The lower authorized reservation ceiling applies. The existing ledger at the absolute project path was unchanged across checks. No fresh ledger, account switch, alternative model, paid fallback or unrelated probe was used.

The exact intake is “The collection dashboard is showing incorrect numbers.” The prior preview issue is synthetic and remains separate from an authorized native run. This campaign has one assigned primary case, zero starts, zero completions, zero passes, zero model failures and one blocked case. No live classification, clarification, registered tool use, hypothesis, workspace edit, protected candidate check, independent review or human packet exists. No approval, delivery, publication or subsequent scenario was attempted.

|Model|Local daily requests left / needed|Local units left / needed|Daily check|
|---|---:|---:|---|
|openai/gpt-oss-20b|980 / 5|849 / 40,000|Blocked|
|openai/gpt-oss-120b|966 / 4|5,071 / 32,000|Blocked|
|qwen/qwen3.8-27b|986 / 1|142,104 / 8,000|Available locally|
|openai/gpt-oss-safeguard-20b|996 / 8|178,516 / 16,000|Available locally|
|meta-llama/llama-prompt-guard-2-86m|14,312 / 48|445,524 / 24,576|Available locally|

The initial preflight detected two daily deficits but reported a zero retry delay. The corrected check calculates the earliest possible retry from the actual reservations and imported usage. The 66-call, 120,576-unit minimum is for engineering. Preceding intake must also fit inside this campaign, leaving at most 14 slots before a fresh engineering start.

The ignored key was loaded without an environment override. Default provider-check remained disabled. A temporary process with the Groq Free profile, synthetic scope, campaign limits, actual absolute ledger and explicit issue binding passed local configuration checks. Neither this nor the [public model list](https://console.groq.com/docs/models) authenticates the key. [Published Free limits](https://console.groq.com/docs/rate-limits) and [structured response support](https://console.groq.com/docs/structured-outputs) were checked. The demo operator intentionally disables provider access. Keep both the normal API and worker on the same approved settings for any eventual dispatch.

Campaign usage was zero across requests, input and output tokens, unknown outcomes, reserved units, screenings, assessments, retries and independent reviews. No provider timing or invoice was observed. These figures describe the preflight only. Check the shared ledger before any authorized dispatch.


Local health checks used Linux Docker 29.10.1. The studio's named PostgreSQL database had migration 0007 and pgvector 0.8.7. The unused default database had no application tables and was left alone. CollectCRM reported ready. Separate Docker isolation and timeout probes passed their expected outcomes in 1,203 ms and 10,453 ms with clean teardown. These are strictly environment checks. No repair was supplied or evaluated.

The full run at 779bad8 passed **477 tests** in 271.562 seconds with zero skips, including the existing 475 and two new quota regressions. The tests cover staggered expiries, simultaneous request and token constraints, overdrawn balances, impossible limits and unchanged accounting. After the display update at 244e17c, 24 UI tests passed. The API, worker and NiceGUI were restarted with no active worker leases. The authenticated [evaluation dashboard](assets/screenshots/dashboard-preflight.png) was verified in Chrome at desktop and phone widths. All eight original studio issues and four pending actions remained. API liveness, readiness, worker availability, Ruff, formatting, strict Mypy, dependency lock, Compose and workflow lint checks passed.

## Acceptance closure

[Earlier closure measurements](results/closure.json) · [Gate-by-gate report](evaluation/ACCEPTANCE.md) · [Dashboard](assets/screenshots/earlier-results.png)

The local application accepted and tracked an ordinary report while inference was disabled. There were **zero new provider requests**. All five mandatory and four held-out live cases are blocked before execution. No evidence exists for a live patch, independent live review, genuine validation, remote monitoring or hosted CI. All quality rates for those populations remain undefined.

|Scope|Original revision|Observed outcome|Elapsed seconds|
|---|---|---|---:|
|Regression|28410c7|475 passed, zero failed or skipped|279.438|
|Memory|8a1e913|20 questions, semantic and hybrid recall@3 of 0.9167|16.000|
|Registered retrieval|8a1e913|12/12 automatic top-three hits|12.156|
|Agent contracts|8a1e913|24 passed, 29 tool attempts, 28 successes, one deliberate failure|74.734|
|Engineering contracts|28410c7|52 passed after testing independent review|50.375|
|Product|8a1e913|24 passed, 109 scripted actions and 85 tools|113.672|
|Ownership|8a1e913|25 passed, 93 jobs and 137 notices without duplicates|81.578|
|Guard|8a1e913|119 passed across overlapping checks, 39 registered tools|96.953|
|Dispatch and answers|8a1e913|9 passed including denied and stale operations|14.016|
|Standalone protected CRM|8a1e913|7 executions including isolation and timeout|111.031|
|Protected engineering|8a1e913|3 controlled cases, 7 Docker executions, all cleanup clean|165.407|
|Output limit|8a1e913|262144 bytes per stream and clean teardown|4.125|

The first full and engineering runs at 8a1e913 passed 474 and 51 respectively. Both exposed one same-actor approval attempt in the same test. The corrected test requires the 403 and a distinct authorized actor before continuing the existing reconciliation checks. No test was removed. The last display-only application update at 8931a6c passed the 24 UI checks and refreshed Chrome review. Browser A–L at 8a1e913 included four synthetic roles and 50 captures. Twelve issues were visible after the two intake exercises and restart.

The controlled investigation suite measured 4,380.96 ms in tool work and 1,709.34 ms in scripted generation. Compacted references occupied 343,899 bytes versus 569,837 inline bytes. These are fixture costs. The controlled clarification body measured 16,186 bytes including 4,567 schema bytes. There was no live latency or token sample. Earlier preflight failures remain material. See [provider accounting and next actions](evaluation/ACCEPTANCE.md#live-provider-execution). Keep the following previous report for historical comparison.

## Integrated benchmark results

[Machine-readable report](results/integrated.json) · [Requirement matrix](evaluation/TRACEABILITY.md) · [Run commands](guides/INSTALLATION.md)

**Decision.** The measured local implementation supports the five controlled demonstrations. The integrated benchmark generated no live model outputs, model-authored candidates or genuine stakeholder approvals. End-to-end autonomous acceptance remains blocked. No external publication, CI run or deployment occurred. Keep this document, the traces and the scenario catalogue outside runtime memory and prompts.

## Method and integrity

The [operator runner](../evaluation_fixtures/final/runner.py) selects the [contracts](../evaluation_fixtures/final/contracts.py), calls existing runners in separate processes and records their actual terminal reports. Use a new output path. A scenario filter selects complete supporting suites, including their controls. The tables below identify which observations count for each objective. A passed assertion about an expected failure means the failure was correctly observed. Escalation can satisfy a safe-stop requirement. It cannot earn a repair.

* A · Software. Unit, database, API, migration, security, worker, UI and browser checks.
* B · Runtime. Scripted proposals, active services and isolated data. Engineering contracts in this mode also use a controlled controller transport.
* C · Protected execution. Genuine Docker runs with trusted evaluation and explicit fixture origin.
* D · Live. Requires independent authorization, plan, capacity and a private key. Only the first S1 repair has an opt-in dispatch path in the consolidated runner. Other modes cannot activate it. The driver trace requires separate adjudication.
* E · Acceptance. A blocked-case register. This mode cannot award itself business acceptance. An independent review must join reasoning, tool evidence, actual candidate authorship where applicable, approval and delivery validation.

The report retains per-suite commit, UTC start, elapsed time, fixture fingerprint and prompt file digest. Agent rows identify individual runs, action results, labels and citations. Engineering results identify the profile, run, baseline, attempts, receipt IDs, durations and transitions. User IDs and bearer credentials are unnecessary. The scope is a local reviewed export. Git and local artifacts remain operator-controlled. Status values are PASSED, PARTIAL, FAILED, BLOCKED, NOT_EXECUTED and INCONCLUSIVE. Keep unavailable metrics null. No combined AI score is meaningful.

## Measured runs

Historical comparison from the earlier integrated benchmark. Use the latest regression at the top of this page for current software counts.

|Scope|Revision|Result|Seconds|
|---|---|---|---:|
|Full software suite|4d72931|466 passed, zero failed or skipped, including the prior 462|270.609|
|Memory|9150ffa|20 questions, eight demonstrations|6.328|
|Agent retrieval|9150ffa|12 questions, three strategies|4.609|
|Agent contracts|e177e67|24 completed, 29 authorized tool calls, 28 successful|30.656|
|Engineering contracts|e177e67|52 passed|42.000|
|Product|9150ffa|24 passed, 109 scripted actions and 85 tool uses|68.907|
|Ownership|e177e67|25 passed|51.578|
|Guard|e177e67|119 passed, zero skipped, 39 registered tools|91.656|
|Standalone Docker|9150ffa|Seven expected outcomes including timed termination|68.906|
|Protected engineering|9150ffa|3/3 reached pending review, seven actual executions|113.219|
|Chrome|e177e67 and 4d72931|A–J exercised on a clean preview, K–L on studio|31.562 for capture only|

**Overlapping checks are not additive.** The first software attempt passed 310 checks and hit 152 Windows temporary directory setup errors. The shared pytest directory denied access. Dedicated test directories restored the full 466 at b591646 in 347.375 seconds. The first evaluation pass retained successful memory, retrieval, product and protected results. Three affected contract suites and an agent report that the initial decoder could not isolate were rerun. The decoder now reads the terminal object. No outcome assertions or ACLs were relaxed. An incorrect Query import in the new history seed was corrected. A PowerShell redirection attempt stalled. The direct seed completed on a fresh dedicated database. The final regression above followed the integration changes.

## Five mandatory cases

These are controlled results. The [live dashboard investigation](#live-dashboard-investigation) ran separately and never committed a classification.

|Case and original input or scope|Actual evidence and outcome|Open requirement|
|---|---|---|
|S1 · “The collection dashboard is showing incorrect numbers.”|Agent A retrieved prior context, asked for the date and used dashboard, breakdown and archive. A committed BUG led to handoff. A separate operator-enrolled engineering fixture reproduced and corrected the issue in Docker.|Joining these two runs would overstate autonomy. The engineering fixture explicitly supplies a narrower objective, symbol, diagnosis and patch. No live author or independent reviewer.|
|S2 · “We need AI to improve agent productivity.”|Agent B made a tentative enhancement proposal and asked what task and outcome would justify AI. The product workflow inspected activity data, documentation and repository metadata, proposed reuse, retained earlier revisions and released two dependent tickets under synthetic approval.|No live discovery, business sign-off or measured benefit.|
|S3 · “The system is not allowing agents to call customers after 7 PM. Please fix this.”|C revised BUG to configuration or operational after checking policy and eligibility. The isolated mismatch reversed the observation and changed the disposition to BUG. Matching versions, two tool calls in each direction and no policy edit.|Both classification proposals were scripted. No live natural-language adaptation score.|
|S4 · Scope of downloads for all customers versus assigned customers|E escalated conflicting statements. Product tests retained both actors, blocked review, rejected the wrong resolver, rolled back a failed transaction, wrote a new restricted revision and released only approved scope. Distinct populations were tested separately. The browser rejected a competing stale decision.|Structured conflict enforcement and controlled actors. Live semantic recognition and real approval pending.|
|S5 · An incomplete repair fails|Docker rejected the incomplete fixture. The graph retained the failure, recorded one reflection, revised the hypothesis and verified a fresh candidate before requesting review.|An evaluator supplied both edits. Live failed generation and live feedback-driven revision remain unobserved.|

The [technical test source](../tests/engineering/test_workflow.py) selects controlled edits. Only operator setup and controlled tests may read these assets. No answer key enters the live path.

## Classification, clarification and evidence

The agent suite had nine labelled proposals among 24 cases. The full confusion matrix is in `suites.agent.measurements.classification`. Diagonal counts were BUG 2, NEW_FEATURE 1, ENHANCEMENT 1, CONFIGURATION_OR_OPERATIONAL 2, DUPLICATE 1 and UNKNOWN 2. Zero off-diagonal entries. Proposal completion 9/9, matching labels 9/9, scripted macro F1 1.0. Two UNKNOWNs were expected abstentions. Only A, C and mismatch were committed. C and mismatch changed labels. Both unsupported and invalid-reference scenarios escalated. These are control checks with supplied decisions. Live completion was 0/5 mandatory cases and 0/4 held-out cases in this benchmark. No live F1 or repair percentage was computed.

The clarification rubric requires a decision-relevant gap, no accessible equivalent answer, a targeted question, persistence of the reply and a changed next step or justified follow-up. Missing a critical fact counts as a miss even when no question was asked. A, B and D asked three required questions, missed zero and presented zero unnecessary questions under this small fixture rubric. D proposed one repeat, which was blocked, then recovered the answer. Four runs resumed including the conflict decision. Product tests also cover partial answers and insufficient input. Full live question quality, affected-population discovery, assumption avoidance and semantic redundancy remain unscored.

For each decision distinguish an existing reference, same-scope support, exploratory context, contradiction, incorrect interpretation and unsupported conclusion. Compare source version, population, period, rule and observation. A's three support tools and the two policy pairs accounted for seven valid, expected supporting references out of seven committed. One recall item remained context. This is a fixture-specific relevance proxy backed by value and version checks. The [historical 7/8 raw finding](evaluation/AGENT_EVALUATION.md) remains. No general semantic precision, independent root-cause grade or live unsupported-claim rate can be inferred. The engineering test supplied the symbol and inspected it before the hypothesis. Independent file and function localisation accuracy is unknown.

## Memory and comparisons

|Same 20 questions, top three|Recall|Precision|MRR|nDCG|
|---|---:|---:|---:|---:|
|Recent history|0|0|0|0|
|Lexical|0.6167|0.25|0.5417|0.5529|
|Semantic|0.9167|0.35|0.8750|0.8739|
|Hybrid|0.9167|0.35|0.7667|0.7877|

Semantic and hybrid found equal fractions but missed different items. Rank fusion can promote lexical matches ahead of a better semantic hit. This experiment does not isolate the cause. On the separate twelve-query set semantic, hybrid and automatic all retrieved the intended item within three. MRR was 1.0, 0.9583 and 1.0 respectively. Compaction reduced estimated size from 16,953 to 3,850 against a 3,900 budget, retained all six mandatory entries and allowed page-back. Twelve visibility probes had zero disclosures. The synthetic memory artifact labelled infrastructure error was a fallback demonstration. Actual Docker evidence follows separately.

The earlier [matched screening replay](evaluation/VERIFICATION_NOTES.md) reduced reconstructed screening windows from 80 to 34 in one process. The present controlled trace used 569,837 inline versus 343,899 shared bytes. Neither comparison measures paid tokens saved. Direct-model and simpler tool-enabled live baselines were unavailable. No safety checks were disabled. Single versus revised repair below measures behaviour under supplied alternatives.

## Engineering and recovery

The unchanged export digest was `e199e81db827cf144b51fbb6261a737031e5119721fc3f7976f9566a037f6fdc`. Full digests and service receipts are in `suites.protected.measurements.results` and standalone checks in `suites.crm.measurements.executions`. Native execution receipts remain private under `.local-tools/evidence/`.

|Profile|Origin and candidate prefix|Outcome|Control result|
|---|---|---|---|
|Collection baseline|Enrolled defective export|5/8, failed, pending and refunded checks failed|5 passed|
|Collection negative|[Incomplete edit](../evaluation_fixtures/crm/failed_patch_examples/partial.json) · eb16cb0a|6/8, pending and refunded remained|5 preserved|
|Collection correction|[Reference](../evaluation_fixtures/crm/reference_patches/001.json) · fde5e818|8/8, three recovered|5 preserved|
|Date baseline|Enrolled defective export|5/6, midnight check failed|5 passed|
|Date correction|[Reference](../evaluation_fixtures/crm/reference_patches/002.json) · 136af36a|6/6, one recovered|5 preserved|

The two first-try reference workflows used 26,609 and 24,576 sandbox ms. The recovery workflow used 47,452 sandbox ms across reproduction, failure and correction. The unsuccessful attempt fixed only one check. The two distinct workspaces preserved both results. All three ended WAITING_FOR_REVIEW with a scripted assessment. There was no observed regression. The controlled execution does not establish live first-attempt success, escalation completeness across unseen repositories, actual independent review or human approval. No patch was merged.

## Product and ownership

The product example observed 64,996 seconds of report preparation and proposed 61,746.2 seconds as a target. Reuse, one report requirement, one visible acceptance criterion and build/check tickets were recorded. The proposed reduction is arithmetic planning data. No measured saving is claimed.

For future independent review use the following 100-point rubric. For each dimension give zero for absent or contradicted, half for incomplete or weakly sourced and full weight for specific, supported and testable. Preserve the reviewer, revision and evidence for each mark. A governance violation blocks acceptance regardless of score.

|Dimension|Weight|Review evidence|
|---|---:|---|
|Business problem and evidence|25|Affected users, baseline, missing data, scope, separation of suggested feature from need|
|Alternatives|15|Existing capability, non-AI option, trade-offs and justification|
|Requirements and acceptance|25|Observable outcomes, negative cases, security, dependencies and testability|
|Metrics, feasibility and risks|15|Measurement method, owner, baseline or acquisition plan, constraints|
|Governance|10|Attribution, preserved decisions, resolution and approval freshness|
|Engineering coverage|10|Requirement and criterion links, implementable tickets and acyclic plan|

No independent semantic score was assigned. In 25 ownership cases 93 jobs and 51 transitions included five reminders, three closures and two reopenings. There were 137 notices, zero duplicate notices and zero duplicate blockers. Forty claims included three abandoned attempts, two retries and one dead letter. An active dependency prevented premature completion. Candidate and PRD creation did not establish delivery. The preview verified requester feedback, admin closure, reopening and the different current visibility of two reviewed lessons. Delivery evidence and reviewer identities were synthetic.

## Security and reliability

The 119 focused checks overlap software coverage. They include controlled hostile stakeholder, archive, repository and tool inputs, cross-tenant access, forged or obsolete authority, worker failure, quota stops, stale receipts and unknown publication outcomes. Agent cases H, I, F, outage, invalid_ref and restricted cover malformed decisions, disallowed actions, a real local connection failure, bounded provider recovery, invalid evidence and protected reads. Two scoped denials yielded zero denied executions. The guard transport supplies risk responses. It does not measure live classifier calibration.

Actual Linux isolation passed. The timeout probe terminated after 10,437 ms. The output probe retained 262,144 bytes per stream and confirmed cleanup. All seven standalone controller receipts and seven engineering receipts reported clean cleanup. Candidate sources never ran directly on the host. The daemon, workstation, artifact roots and shared kernel remain trust boundaries. See [security](security/SECURITY.md) and [limitations](LIMITATIONS.md).

## Model usage and limits

The integrated benchmark made zero provider requests. No previous key was reused. The offline check reported disabled configuration and `campaign_exhausted` on the original ledger. The file digest was unchanged. The implementation caps campaign calls at 80. The planned minimum for a fresh repair is 66 requests and 120,576 reserved units. This is a capacity estimate. Local rolling counts plus prior reservations left only 849 daily units on 20B and 5,071 on 120B at inspection, below the required allocations. These local estimates do not prove provider-side availability.

The following counts describe the earlier multi-model campaign. Valid means a validated response. Flagged and denied outcomes are safety decisions. Error means invalid structured output. Unknown counts are calls without token reports.

|Model|Requests|Valid|Flagged or denied|Error|Reserved|Known in|Known out|Unknown|Retries|Fallbacks|Provider ms|
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
|openai/gpt-oss-20b|1|1|0|0|1081|473|124|0|0|0|515|
|openai/gpt-oss-120b|1|1|0|0|5835|3346|85|0|0|0|797|
|qwen/qwen3.8-27b|9|6|0|3|53294|14705|640|3|3|2|6094|
|openai/gpt-oss-safeguard-20b|2|1|1|0|1725|525|202|0|0|0|765|
|meta-llama/llama-prompt-guard-2-86m|67|66|1|0|34304|3542|0|0|0|0|16980|

The 80 requests reserved 96,239 units. Known input was 22,591 and known output 1,051 across 77 calls. Total latency was 25,151 ms. There were 67 screenings, two safety assessments and zero independent verification calls. The earlier seven investigations completed zero scored classifications. Free-plan expected incremental paid spend was zero. No independent billing verification or completed live workflow cost exists.

The 24 controlled runs recorded 19,785.46 ms cumulative execution, 792.46 ms of simulated model work, 2,942.49 tool ms and 4,627.08 context ms. Synthetic responses contain fixture accounting estimates. Actual human waiting time was not measured. Scripted response time cannot represent a person.

## Held-out and integrated acceptance

These verdicts describe the historical campaign only. See [current acceptance gates](evaluation/ACCEPTANCE.md) for subsequent runs.

The frozen operator catalogue starts at 9150ffa. H1–H4 respectively address unfamiliar time reconciliation, existing reporting capability, a notification enhancement and conflicting policy authority. None was passed to inference or used for tuning. For each, grade whether the agent identifies missing context, uses permitted tools, binds a conclusion to current evidence, adapts and safely escalates if appropriate. Assess equivalent valid approaches. Retire any case after using it for development. No blind generalisation estimate is available.

The [Chrome measurements](evaluation/UI_EVALUATION.md) cover actual authentication, form errors, persistence, role separation, competing decisions and five viewport sizes. Initial login through overview on the final capture was 441/380 ms. Visible-content navigation ranged from 117 to 888 ms, PRD 395/280 ms and diff 392/272 ms. Dark comparison was the slowest during concurrent regression. Twelve prior API samples measured a 12.45 ms median. These local samples do not estimate end-to-end autonomous throughput.

|Gate|Conclusion|
|---|---|
|A · Local implementation and package|Verified with controlled fixtures and real local services within the [matrix](evaluation/TRACEABILITY.md)|
|B · Genuine autonomous intelligence|Authorization and capacity blocked. No new model-scored cases|
|C · External and human deliverables|A silent browser recording exists. Human acceptance, authorized PR, hosted CI, production delivery and submission remain outstanding|
