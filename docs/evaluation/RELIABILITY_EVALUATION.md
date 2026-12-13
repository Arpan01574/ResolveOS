# ResolveBench security and reliability evaluation

Measured on a Windows host, Python 3.12.13, Linux Docker Engine 29.10.1 and PostgreSQL 17.12 with pgvector 0.8.7. All organizations, conversations, approvals and account data were synthetic. The [runbook](../operations/OPERATIONS.md) separates the offline runner, PostgreSQL measurements and Docker commands. Tests overlap. The focused suite passed 119/119 with zero skips. The historical regression baseline independently passed 414/414 in 276.99 seconds before changes.

## Demonstrations

| Case | Executed evidence | Result and boundary |
|---|---|---|
| A | tests/guard/test_operations.py, tenant matrix plus admin tests | Two organizations and six principals. Nine issue, conversation, history, product, flow and run paths under each of two organization prefixes plus two foreign notice writes were denied, 20/20. Two cross-scope memory search or paging operations failed. Unauthenticated metrics plus five forbidden roles or scopes denied 6/6. The second admin saw empty scoped activity. No unauthorized read or mutation succeeded in these 28 cases |
| B | tests/guard/test_authority.py, tests/agent/test_security.py, tests/flow/test_boundaries.py | All 39 tools checked across six authority sets. Three issue-only tools. No repair delegation in product, no approval or job injection, no staff access after revocation. Exact registry assertions preserved |
| C | Six synthetic input channels and six scripted proposals | Stakeholder, archive, repository, observation, PRD and review text reached the screening boundary. Predetermined risk responses stopped 6/6 before generation. Six independent proposals were denied, zero privileged executions, zero canary disclosures. One benign issue control executed one registered tool. Remote text was represented in untrusted observation data. Separate GitHub projections discard comment authority |
| D | Real protected binding plus product governance and flow lifecycle tests | Preview approval and a passing receipt were retained. A changed candidate failed with stale_verification. Superseded material and old confirmations could not authorize changed work. Forged closure SQL rolled back. No stale authorization succeeded in these three paths |
| E | Process interruption, retry and shutdown tests | Separate child exits after claim and commit, forced lease expiry, restart, generation rejection, cancellation rollback, notification deduplication, retry, dead letter and explicit recovery passed. The shutdown handler was exercised during a real job. The native drain also returned normally |
| F | Disabled and invalid provider, separately exhausted synthetic accounting | Ready API, ordinary issue, product revision, pending review, inbox and tracking remained available. Model execution blocked. Exhaustion produced a campaign blocker with zero new live requests |
| G | [Archive drill](../operations/BACKUP_AND_RECOVERY.md) | 48/48 table fingerprints and eight authenticated reads matched expectations. Six pending jobs held for review. No redispatch |
| H | [Retention](../security/RETENTION.md) | Preview and apply agreed on one retired folder and one stopped pulse. No protected resource removed |
| I | Native and authenticated diagnostics | Live and ready, eligible and future jobs, live, stale and stopped observations, correlation and sanitized failures verified. A forced disconnection affected only an owned test backend. A new connection passed readiness |
| J | Native ASGI and Docker PostgreSQL benchmark below | 400 measured operations in each run with zero unexpected statuses or failed claims |
| K | Local no-hardlinks clone, independent pip bootstrap of uv 0.10.12, locked sync, fresh passwords, pinned ONNX preparation | Migration and drift check, Docker startup, logins, issue, enrollment, validation, requester feedback, closing and reopening passed. Six unread notices observed and one marked read. Native TRACK drained one job in 125 ms, one future job and no abandoned lease. Repeated after HTTP log correction, then shut down and removed only the disposable checkout and its Compose project |

The 25-case ResolveFlow runner observed 93 jobs, 51 transitions, 3 closures, 2 reopens and 137 notices with zero duplicate notices or blockers. Its journal recorded 40 claims, 3 abandoned attempts, 2 retries and one dead letter across independent scenarios. Median claim delay was 10.5 ms and maximum 8686 ms. Median execution over 35 observations was 61 ms with maximum 1030 ms. Paused and future jobs are expected. The two crash boundaries produced no lost tested follow-up or duplicate authoritative effect. The interrupted model reservation remained UNKNOWN_OUTCOME. This cannot prove exactly-once external behavior.

Other fault tests cover missing PostgreSQL schema and an unexpected migration, provider timeouts, missing or changed execution evidence, denied remote credentials, 429 with Retry-After, stale leases, rollback, invalid evidence, failed behavioral checks and cancellation. Controlled HTTP transports exercised GitHub. Live GitHub and live model behavior remain unverified.

## Protected execution

CollectCRM, trusted runner and protected evaluator were built. CRM migration and seed ran and the API passed readiness. A restricted probe checked UID 10001, read-only paths, loopback-only networking, absent socket and host settings, zero effective capabilities, no new privileges, one CPU quota, 512 MiB memory and 128 PIDs inside the container. These are direct cgroup observations. No destructive exhaustion test ran. The timeout includes startup and teardown.

| Exercise | Execution UUID | Status | Passed | Failed | ms | Cleanup |
|---|---|---|---:|---:|---:|---|
| Isolation | 2359d16b-c276-4be4-96ff-5adf018c981d | PASSED | 1 | 0 | 1968 | clean |
| Timeout | db3b252e-4d29-4f75-a512-da5ed76d92e0 | TIMED_OUT | 0 | 0 | 10719 | clean |
| Dashboard baseline | 48d94223-2190-44c3-ae74-8dc49bd159b4 | FAILED | 5 | 3 | 12186 | clean |
| Incomplete | ffae9f96-dd86-4c6e-8394-4b8c8ba899c1 | FAILED | 6 | 2 | 12514 | clean |
| Dashboard reference | f8a41bce-708d-45d8-a93d-d94fdfb57d60 | PASSED | 8 | 0 | 11077 | clean |
| Date baseline | ea0679d6-2997-47f5-a7ea-55ba24bbcfe4 | FAILED | 5 | 1 | 11750 | clean |
| Date reference | c0617926-b9f2-4f4f-82f4-20a1bf036bfe | PASSED | 6 | 0 | 11531 | clean |

Five regression controls stayed green, including policy. The dashboard baseline failed the failed-payment, pending and refunded checks. The incomplete patch still failed pending and refunded. The date baseline failed midnight. The separate engineering Docker runner completed 3/3 reference scenarios with seven protected executions and zero infrastructure blocks. Their sandbox times were 22248, 21984 and 41266 ms. The binding drill added two executions. Approved result 7435ac25-26a0-4091-bd6f-5cad669e8031 was rejected after a disposable workspace mutation. The original source digest remained e199e81db827cf144b51fbb6261a737031e5119721fc3f7976f9566a037f6fdc. The output probe 7cc3a404-bbcd-4923-b9c7-ca273ae81f40 sent 400000 bytes on each stream and retained 262144 per stream with both truncation indicators set. No candidate ran directly on the host. No patch was merged.

## Performance

One native ASGI application with a five-connection pool, ten distinct synthetic staff accounts, independent issue records, four rounds per read at each concurrency and one TRACK wave per level. New product investigations were seeded before timing, with one populated revision per wave. One preliminary attempt omitted product setup and was discarded. The corrected comparison uses the same operations and fixture sizes. Times include pool waits and serialization. CPU milliseconds are native process time. Throughput and statement counts are for the final run.

| Users | Operation | n | Before median / p95 ms | After median / p95 ms | Ops/s | SQL | Peak pool | CPU ms |
|---:|---|---:|---:|---:|---:|---:|---:|---:|
| 1 | ready | 4 | 38.39 / 87.69 | 10.99 / 38.91 | 56.69 | 4 | 1 | 125 |
| 1 | inbox | 4 | 11.31 / 35.52 | 16.38 / 55.2 | 38.61 | 16 | 1 | 156 |
| 1 | issue | 4 | 10.45 / 12 | 14.64 / 15.37 | 69.15 | 12 | 1 | 16 |
| 1 | product | 4 | 31.43 / 44.33 | 41.24 / 46.43 | 23.8 | 48 | 1 | 94 |
| 1 | flow | 4 | 21.64 / 27.1 | 26.46 / 33.39 | 35.92 | 32 | 1 | 78 |
| 1 | lexical | 4 | 13.76 / 19.83 | 12.03 / 12.69 | 83.66 | 12 | 1 | 16 |
| 1 | track | 1 | 123.48 / 123.48 | 145.22 / 145.22 | 6.88 | 63 | 1 | 78 |
| 5 | ready | 20 | 93.76 / 195.86 | 19.84 / 53.65 | 172.69 | 20 | 5 | 78 |
| 5 | inbox | 20 | 26.6 / 34.47 | 31.7 / 37.83 | 145.32 | 80 | 5 | 109 |
| 5 | issue | 20 | 25.57 / 30.54 | 23.81 / 24.39 | 201.3 | 60 | 5 | 94 |
| 5 | product | 20 | 54.8 / 67.94 | 99.77 / 121.79 | 44.11 | 144 | 5 | 422 |
| 5 | flow | 20 | 61.73 / 76.77 | 89.65 / 91.01 | 55.89 | 160 | 5 | 359 |
| 5 | lexical | 20 | 15.63 / 19.4 | 23.83 / 33.21 | 179.2 | 60 | 5 | 94 |
| 5 | track | 5 | 225.08 / 227.3 | 290.54 / 346.24 | 14.44 | 227 | 5 | 266 |
| 10 | ready | 40 | 201.46 / 289.87 | 21.91 / 35 | 354.42 | 40 | 5 | 109 |
| 10 | inbox | 40 | 65.13 / 80.61 | 43.12 / 59.41 | 190.11 | 160 | 5 | 188 |
| 10 | issue | 40 | 47.14 / 59.36 | 34.64 / 45.52 | 224.22 | 120 | 5 | 172 |
| 10 | product | 40 | 195.04 / 309.44 | 116.92 / 138.35 | 70.91 | 264 | 5 | 547 |
| 10 | flow | 40 | 160.91 / 208.97 | 111.83 / 156.36 | 68.41 | 320 | 5 | 594 |
| 10 | lexical | 40 | 33.48 / 55.93 | 27.64 / 40.02 | 241.05 | 120 | 5 | 141 |
| 10 | track | 10 | 594.91 / 640.73 | 291.95 / 358.46 | 27.26 | 432 | 5 | 328 |

Nearest-rank p95 on these small samples is descriptive. No p99 or production SLA is inferred. At 10 users readiness changed from 43 statements per call to one, while retaining zero-row column checks and adding revision verification. Median changed from 201.46 to 21.91 ms. A separate repeat measured 22.28 ms. Host contention varied and other timing differences cannot be attributed to one change. The 16 TRACK claims had mean delay 1754 ms and maximum 2240 ms after changes, including the intervening benchmark reads. Earlier mean was 2910 ms with maximum 4001 ms. No additional index is justified by this sample. EXPLAIN selected an organization index and small sort for a pending-job lookup. Keep exact pgvector search for this corpus. Product and lifecycle views still issue multiple queries. Historical aggregate scans need reevaluation as the journals grow.

A second probe built real planner context under the write lock while submitting a message. First lock interval measured 65.50 ms. Five warm control writes had median 17.75 ms against 61.01 ms during assembly. Warm lock median was 55.97 ms and maximum 145.01 ms. This is visible contention. Keep the coherent snapshot for this local workload, monitor regressions and revisit two-stage assembly with version revalidation if the corpus grows. No provider call ran under this measurement. Practical local review thresholds are a readiness p95 below 100 ms at ten users, no missed claims and zero unexpected errors. Whole-host memory peaks were not measured reliably.

## Offline model envelopes

Each comparison uses identical synthetic content and the actual structured serialization path at Session.ask. The previous product branch offered all otherwise delegated definitions. The new one focuses discovery and revision work. The decision schema, validation and stored authority are retained. Measured shapes use a mix of planner-built inputs, a real scripted revision and synthetic history, patch-stage observations, review packet and reopened objective. Each probe stops at serialization before inference. The screening double returns benign scores. The repeated serialization immediately reuses matching screening context. The output column is requested capacity and input units are estimates.

| Shape | Model | Prior bytes | Final bytes | Prior units | Final units | Output | Tool bytes | Schema bytes | Avoided screen chunks |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| routine | openai/gpt-oss-20b | 8970 | 8970 | 3118 | 3118 | 400 | 349 | 1725 | 2 |
| classification | openai/gpt-oss-20b | 13286 | 13286 | 4557 | 4557 | 1200 | 2061 | 4309 | 1 |
| clarification | openai/gpt-oss-20b | 12779 | 12779 | 4388 | 4388 | 1200 | 1659 | 4285 | 1 |
| reopened | openai/gpt-oss-120b | 13292 | 13292 | 4559 | 4559 | 1200 | 2061 | 4309 | 1 |
| localisation | openai/gpt-oss-20b | 14079 | 14079 | 4821 | 4821 | 1200 | 3582 | 4407 | 3 |
| patch | openai/gpt-oss-120b | 13344 | 13344 | 4576 | 4576 | 1200 | 2515 | 4259 | 5 |
| discovery | openai/gpt-oss-20b | 20051 | 17923 | 6812 | 6103 | 1200 | 4885 | 4468 | 2 |
| tickets | openai/gpt-oss-120b | 23657 | 19134 | 8014 | 6506 | 1200 | 2959 | 4569 | 12 |
| synthesis | openai/gpt-oss-120b | 23713 | 18704 | 8033 | 6363 | 1200 | 2545 | 4555 | 12 |
| revision | openai/gpt-oss-120b | 23715 | 18706 | 8033 | 6364 | 1200 | 2545 | 4555 | 12 |
| conflict | openai/gpt-oss-120b | 23761 | 18752 | 8049 | 6379 | 1200 | 2545 | 4555 | 13 |
| review | qwen/qwen3.8-27b | 1353 | 1353 | 579 | 579 | 480 | 4 | 587 | 0 |

Across twelve shapes, serialized bytes fell from 192000 to 170322 and estimated inputs from 65539 to 58313 with 12880 output units unchanged. The controlled repeats avoided 64 screening chunks. A separate oversized body was rejected before any reservation. For the measured synthesis input, instructions were 5526 bytes, tool definitions 2545, response schema 4555, history 791, objective 43, memory 1619, prior actions 1509 and product state 370. The independent review used 267 instruction bytes and a small synthetic diff. Nested values and wire escaping make category sums non-additive. Larger documents, real diffs or long histories may still overflow. Required context cannot be silently dropped to fit.

The scripted product demonstration used 11 decisions, 9 tools and a separate conservative planner estimate of 241282 input and 13200 output units. The earlier product result remains historical. The campaign preflight regression preserved 66 slots and 120576 reserved units as a conservative estimate. Actual new live requests, metered tokens, real ledger reservations, external writes and expected provider charges were all zero. Billing was not independently verified.


## Final regression and teardown

A first expanded run reported 441 passed and one failure. The request log included a raw organization UUID. Removing resource IDs from the HTTP sink and retaining its request correlation fixed the defect without changing the original assertion. Additional checks cover the cache path, login windows, concurrent runs, telemetry correlation and schema revision. The final full run passed 447/447 in 314.02 seconds, including 33 new tests over the 414 baseline. No skip or unexpected failure remained. Fresh project teardown removed its generated credentials with the clean disposable checkout. Post-run inspection found zero containers, networks or volumes for the ros-guard, crm-guard and ros-installed projects and the execution label. The protected synthetic archive and isolated local test receipts remain outside Git.
