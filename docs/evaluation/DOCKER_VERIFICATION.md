# Docker verification

[Documentation](../README.md) · [Evaluation](../README.md#evaluation) · [Results](../FINAL_EVALUATION.md)

The [installation guide](../guides/INSTALLATION.md#verification) covers setup and image builds. Use a Linux Docker engine, dedicated test databases and disposable Compose projects. Leave the original CollectCRM source unchanged. These measurements describe controlled runs with supplied patches.

## Persistence and privileges

A fresh PostgreSQL 17 installation loaded pgvector and returned three dimensions for a three-element vector. Alembic reported no pending model changes. The API used the restricted `resolveos_app` role. It lacked
superuser, database creation, role creation, RLS bypass and public schema
creation privileges. A schema write, issue event UPDATE and DELETE and
agent event UPDATE all returned SQLSTATE 42501.

Liveness, readiness and valid login returned HTTP 200. Invalid login and
anonymous access returned 401. Requester audit access returned 403.
Creating an issue and posting a reply both returned 201. Docker recorded
new start times for the API and database
after restart. The same issue retained version 2, both messages and both
ordered events (`ISSUE_CREATED`, `MESSAGE_ADDED`) with matching IDs.
The original token worked and a fresh login succeeded.

## CollectCRM and protected results

CollectCRM migrated to `crm_001`. Seeding
created 12 agents, 240 customers, 1,500 activities, 600 calls, 1,509 payments
and one policy. Both API and diagnostic roles had SELECT on payments without
INSERT or UPDATE. Readiness returned 200 and anonymous access returned 401.

Run both commands from the repository root. The first exercises isolation, timeout and defect cases. The second runs the [engineering workflows](ENGINEERING_EVALUATION.md) with scripted decisions and real Docker execution.

```powershell
uv run --locked --group semantic python -m evaluation_fixtures.crm.evaluate
uv run --locked --group semantic python -m evaluation_fixtures.engineering.runner --docker
```

| Case | Passed | Failures |
|---|---:|---|
| Aggregation baseline | 5/8 | Failed, pending and refunded payments |
| Incomplete edit | 6/8 | Pending and refunded payments |
| Aggregation reference | 8/8 | None |
| Date boundary baseline | 5/6 | Midnight |
| Date boundary reference | 6/6 | None |
| Combined baseline | 5/9 | All four defects |
| Both references | 9/9 | None |

A deliberately incorrect filter also broke a passing regression control. An evaluator failure, a timeout and an infrastructure error have separate outcomes. See the [expected observations](../engineering/DEFECT_ENVIRONMENT.md).

All 17 execution IDs and workspace IDs were distinct. The approved source
SHA-256 stayed `e199e81db827cf144b51fbb6261a737031e5119721fc3f7976f9566a037f6fdc`.
The receipt review checked suite membership, evaluator output, recorded
counts, diffs, baseline and partial observations, and engineering issue,
patch and workspace bindings. No checks were skipped and no evaluator logs
were truncated. The seven workflow executions ended in three verified
attempts awaiting human review. No approval or publication followed.

## Runtime isolation

* The offline probe saw only loopback. The running incorrect candidate could
  reach its private database at `store:5432`. A UDP route check for the
  documentation address 192.0.2.1 returned `ENETUNREACH` without sending data.
* The candidate ran as UID 10001 with zero effective capabilities and
  `NoNewPrivs=1`. Writes under `/app` and `/app/sample_crm` failed. A write in
  `/tmp` succeeded. The Docker socket, evaluator, host checkout, environment
  files, selected host credential variables and synthetic sentinel were absent.
* The separate non-root evaluator had a read-only `/check.py` and no candidate
  tree. Its SHA-256 matched the reviewed verifier byte for byte.
* The running candidate reported `cpu.max=100000 100000`, `memory.max=536870912`,
  `memory.swap.max=0` and `pids.max=128`. Additional trusted offline probes
  used the same restricted Docker launcher. Two busy workers produced 15
  throttled periods and 1,471,396 µs throttled. A single 520 MiB allocation
  triggered `OOMKilled=true` with exit 137. At 128 tasks the kernel refused
  another thread and the cgroup recorded one maximum-limit event.
* A running 300 s sleep hit the 10 s deadline. The controller returned
  `TIMED_OUT` after 10.609 s including cleanup. A separate 300,000-byte
  output probe on each stream retained 262,144 bytes per stream with both
  truncation flags set.

## Teardown

Every receipt reported clean teardown. There were no execution-labeled
containers, networks or volumes, and all six Compose services stayed healthy.
After scoped teardown of just the two test projects and their synthetic
volumes, Docker listed no containers or volumes and only the default
`bridge`, `host` and `none` networks. All five images remained.
