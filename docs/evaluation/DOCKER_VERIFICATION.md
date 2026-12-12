# Docker verification

**The application and sandbox runtime checks passed at
`999912d`.** Both baseline defects reproduced. The independent evaluator
accepted both reference repairs, rejected a partial repair and caught a
regression in a deliberately incorrect one. No candidate ran on the host.
No patch was merged. Keep this operator report out of agent context.

## Engine and images

Docker Desktop's `desktop-linux` context served Linux/amd64 on WSL 2 with
cgroup v2. The Docker client and server both reported 29.10.1. Compose
5.8.1 validated both projects with their test, tools and applicable build
profiles. The four project images built locally. PostgreSQL used the pulled
pgvector image. IDs below identify the local images used in this run.

| Image | SHA-256 image ID |
| --- | --- |
| `resolveos:dev` | `a48d2400daf5735abcb8ae3161a18931741bf893be85036b6787ec6b27247bd0` |
| `collectcrm:dev` | `6223bd08ae6d64c10199aadbb39f2ab450c20c039a2dcfc5426dfccd7f600085` |
| `collectcrm-runner:dev` | `fac1af06e53696800855570b7ee6b52a68366bd39c0335aecea6b8474b57f349` |
| `collectcrm-check:dev` | `15d7c4b24672f93e79a18940a330292ba9961a33f881caac6bb0a221aad4abdf` |
| `pgvector/pgvector:0.8.7-pg17` | `b513c48566e4777cd3370451400000c78eda6a08131d68f4c31d4a76f27bd8fd` |

## Persistence and privileges

The disposable `ros-verify-1213` project started from an empty volume.
PostgreSQL 17.12 initialized pgvector 0.8.7. A three-element vector returned
dimension 3. Alembic reached `0004` and `alembic check` found no new
upgrade operations. The API connected as `resolveos_app`. The role lacked
superuser, database creation, role creation, RLS bypass and public schema
creation privileges. A schema write, issue event UPDATE and DELETE and
agent event UPDATE all returned SQLSTATE 42501.

Liveness, readiness and valid login returned HTTP 200. Invalid login and
anonymous access returned 401. Requester audit access returned 403.
Creating issue `781b289b-f70b-4c68-ab46-7f3c91b55e20` and posting a reply
both returned 201. Docker recorded new start times for the API and database
after restart. The same issue retained version 2, both messages and both
ordered events (`ISSUE_CREATED`, `MESSAGE_ADDED`) with matching IDs.
The original token worked and a fresh login succeeded.

## CollectCRM and protected results

The disposable `crm-verify-1213` project migrated to `crm_001`. Seeding
created 12 agents, 240 customers, 1,500 activities, 600 calls, 1,509 payments
and one policy. Both API and diagnostic roles had SELECT on payments without
INSERT or UPDATE. Readiness returned 200 and anonymous access returned 401.

Request `4364aac0-186e-4a43-9acd-88f47ab7a37d` returned 15,000,000 paise
for the selected reporting day and matched the service log. Read-only SQL showed 12,000,000
settled and 3,000,000 failed. All four incorrect totals and counts matched
the [expected observations](../engineering/DEFECT_ENVIRONMENT.md). The calling policy
allowed 18:59 and returned `OUTSIDE_HOURS` at 19:00 in Asia/Kolkata.

Both commands exited zero. The first ran the seven standard isolation,
timeout and defect cases. The second ran [workflows A, B and C](ENGINEERING_EVALUATION.md)
with scripted decisions, real Docker verification and no live model calls.

```powershell
uv run --locked --group semantic python -m evaluation_fixtures.crm.evaluate
uv run --locked --group semantic python -m evaluation_fixtures.engineering.runner --docker
```

Three additional controller runs covered an incorrect filter counting only
failed payments and the complete nine-check suite before and after applying
both references in one workspace. The combined repair recovered all four
defect checks and preserved catalog, records, filter, policy and productivity.
The deliberately incorrect edit broke the filter control. A failed check
below means the protected evaluator exited 1. Completed passes exited 0.
The timeout had no evaluator exit code.

| Run | Passed | Failed checks | Elapsed ms | Execution ID |
| --- | ---: | --- | ---: | --- |
| Isolation | 1/1 | — | 1671 | `64f538af-6684-4469-b320-1441ea366de1` |
| Timeout | Timed out | — | 10609 | `f363e538-04f3-42d3-8e48-e2cf7838f710` |
| Dashboard baseline | 5/8 | failed, pending, refunded | 11764 | `73913b24-a5ed-4a33-87c2-329c89cff2cd` |
| Partial | 6/8 | pending, refunded | 12858 | `29ca0e49-821e-498f-9ea2-ff80b2df140c` |
| Reference 001 | 8/8 | — | 11890 | `5f680b51-287c-403f-9b0d-cac9a6185e0a` |
| Date baseline | 5/6 | midnight | 10422 | `794a700b-1a85-4c32-97aa-13b7c32ba18b` |
| Reference 002 | 6/6 | — | 12625 | `19671b27-8b7d-4953-ab18-39818aa8b944` |
| Incorrect | 5/8 | filter, failed, pending | 11250 | `9257dc80-b804-4d40-b452-3879618cef03` |
| Combined baseline | 5/9 | failed, pending, refunded, midnight | 10500 | `4fe0df99-6ac6-4ab4-b16e-4eab7cea105c` |
| Both references | 9/9 | — | 10781 | `874520f0-e189-4b06-8e74-27ad55b7f294` |
| A baseline | 5/8 | failed, pending, refunded | 10640 | `ac6420ac-b9ba-4a64-9ff5-cc8d632ff2e4` |
| A reference | 8/8 | — | 10827 | `b0a6428b-092a-4cac-8f5b-5a10502adc0f` |
| B baseline | 5/6 | midnight | 10655 | `e9e1e10b-c642-45d6-8888-c0a883090084` |
| B reference | 6/6 | — | 10422 | `6c144666-7349-46d5-8a71-c4046896e328` |
| C baseline | 5/8 | failed, pending, refunded | 11031 | `a9667659-555c-4998-81eb-de7bc284c0ba` |
| C partial | 6/8 | pending, refunded | 10859 | `279d90f2-efae-487a-b9af-0a9e3fde10a0` |
| C reference | 8/8 | — | 10594 | `5c084fab-c127-44ec-a5e0-3b5b7b883707` |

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
  tree. Its file SHA-256 matched the checked-in verifier byte for byte
  (`054f71062c8446db57e8a2138573e70f4e22ca3177ed06764f6b37c4f09f6c3f`).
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

## Regression, cleanup and evidence

The full locked semantic suite used the two disposable container test
databases. The first attempt hit Windows permissions on inherited temporary
and artifact directories. Fresh run-specific paths allowed **325 passes,
zero failures and zero skips in 148.43 s**. Pytest emitted one warning about
writing its cache. Ruff passed, formatting checked 192 files and strict
Mypy passed on 90 source files.

Every receipt reported clean teardown. There were no execution-labeled
containers, networks or volumes, and all six Compose services stayed healthy.
After scoped teardown of just the two test projects and their synthetic
volumes, Docker listed no containers or volumes and only the default
`bridge`, `host` and `none` networks. All five images remained.

On the verification host, the ignored directory
`.local-tools/docker-evidence-1213-r2/` contains `verification.json` with
selected console output and `<workspace>/<execution>/result.json` with
per-run metadata. Completed evaluations also have a diff and bounded logs.
These are local, operator-writable records. They do not establish hosted CI,
production durability or resistance to hostile multi-tenant workloads.
