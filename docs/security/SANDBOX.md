# Engineering sandbox

[Documentation](../README.md) · [Security and operations](../README.md#security-and-operations)

## Observed enforcement

[Docker probes](../evaluation/DOCKER_VERIFICATION.md#runtime-isolation) verified a running candidate’s
read-only source, private database route, denied external route and absent
host secrets. A separate restricted process reached the task ceiling,
experienced CPU throttling and was OOM-killed above 512 MiB. Both captured
streams stopped at 256 KiB. A timed process was terminated. The independent
verifier matched its reviewed code digest. All 17 retained executions used
distinct workspaces and left no labeled Docker resources.

## ResolveEngine integration

The [engineering workflow](../engineering/REPAIR_WORKFLOW.md) reserves a stable operation
before calling this controller. It resolves all four local image IDs and
uses the IDs for execution. The baseline and candidate must match these
IDs, profile and data version. Review rereads the controller result, diff
and both logs, including the typed protected observations. Ambiguous HTTP
failures and malformed artifacts cannot establish a reproduced defect.
Use the existing recovery command only for the scoped workspace. Pruning
logs before approval invalidates eligibility. The scripted
engineering runner completed all three workflows with seven real protected
executions. See the [execution records](../evaluation/DOCKER_VERIFICATION.md).

## Operator boundary

Only a trusted local operator may run this CLI from a reviewed checkout.
Docker daemon control carries host-level privilege. Use a dedicated Linux
container engine with cgroup v2, internal isolated bridge support and a local
Docker CLI. Never expose a shell, the CLI itself, Docker privileges or the
operator's filesystem to an agent. No web route launches execution.

## Prepare and inspect

The controller requires docker on PATH. Before rebuilding, check that
`docker version` shows both client and server. The local verification used
Docker Desktop with its WSL 2 Linux engine and Compose 5.8.1.
Use a local Linux engine and rebuild the evaluator after verifier changes.
Only the repository operator should run the complete matrix from
[DEFECT_ENVIRONMENT.md](../engineering/DEFECT_ENVIRONMENT.md).

```powershell
docker version
docker info
docker compose version
docker compose --env-file .env.crm -f compose.crm.yaml pull crm-db
docker compose --env-file .env.crm -f compose.crm.yaml build crm runner evaluator
$w = uv run python -m resolveos.sandbox create | ConvertFrom-Json
uv run python -m resolveos.sandbox inspect $w.id
uv run python -m resolveos.sandbox files $w.id
uv run python -m resolveos.sandbox search $w.id collections
uv run python -m resolveos.sandbox read $w.id business_docs/operations.md
uv run python -m resolveos.sandbox apply $w.id candidate.json
uv run python -m resolveos.sandbox diff $w.id
$r = uv run python -m resolveos.sandbox test $w.id --suite collection_dashboard | ConvertFrom-Json
uv run python -m resolveos.sandbox result $w.id $r.execution_id
uv run python -m resolveos.sandbox discard $w.id
uv run python -m resolveos.sandbox cleanup $w.id
```

Generate .env.crm first using the [CRM guide](../engineering/CRM.md). create optionally
accepts --issue UUID, a correlation reference with no authority. Supply
candidate.json as an operator-selected UTF-8 file. The agent interface must accept only structured edits.
Pass validated bytes to `Workspace.apply` and reject host paths.

```json
{"edits":[{"path":"collection_crm/analytics.py","before":"class Window(","after":"class Window("}]}
```

The example deliberately illustrates a rejected no-op. Supply a unique exact
before string and a different after value. Up to eight sequential replacements
in analytics.py, main.py or dialer.py may be submitted in one 32 KiB patch.
Each resulting file must fit 64 KiB. No creation, deletion, command evaluation
or Git hooks. Changes are validated in memory before an atomic state replacement.
Start another workspace for each new patch. Reads and diffs return up to 12,000
characters from --offset. Searches return at most 50 excerpts of 240 characters.

## Execution and recovery

Snapshots store a fixed allowlist of normalized text and a SHA-256 digest.
No Git history, provisioning, seed generator, evaluator or credential files
are exported. The controller rejects stale snapshots. It serializes execution
with a process lock, materializes one read-only source mount and records a
RUNNING result before launching Docker. The runner imports only inside Docker.

* isolation runs a trusted probe with networking disabled. timeout_probe runs
  a fixed sleep, confirms the process is running and exercises the deadline.
* crm_regression, collection_dashboard, date_boundary and candidate_verification
  launch a private internal bridge, disposable PostgreSQL on tmpfs, trusted
  migration and seed jobs, the candidate service and a separate black-box
  evaluator. The candidate receives only ephemeral API and restricted DB
  credentials. No host ports are published. The evaluator contains tests
  without reference patches. Images must be prebuilt and are never pulled
  by the execution controller.
* Candidate limits are one CPU, 512 MiB memory with no extra swap, 128 PIDs
  and 64 MiB noexec temporary storage. These conservative limits target one
  small Python API. The non-root process has a read-only root, no extra
  privileges, no capabilities or host socket. The default deadline is
  90 seconds for the whole run. Set --timeout between 1 and 180 seconds.
* Only a complete boolean report from the dedicated evaluator matching both
  suite and process exit status can pass. Terminal outcomes are PASSED,
  FAILED, TIMED_OUT, REJECTED and INFRASTRUCTURE_ERROR. Exit code 0 means
  pass, 1 means failed checks, 2 means an operational problem. Cancellation
  is not implemented. Missing reports and startup errors never count as passes.
* The controller emits JSON on stderr. Each result lives under
  `.local-tools/artifacts/WORKSPACE/EXECUTION` with result.json, patch.diff and
  completed verifier stdout/stderr bounded to 256 KiB per stream. The exit
  code is the verifier or probe process code. Candidate stdout is discarded.
  The protected verifier writes a reports= record to stderr with numeric
  dashboard observations. The acceptance harness rejects absent, ambiguous
  or truncated evidence when checking the expected failures.
  An explicit `RESOLVEOS_ARTIFACTS` path takes precedence. An existing
  `sandbox_artifacts/` directory remains the default for older installations.
  To migrate it, drain active jobs and move the entire directory, including the
  controller lock, to an unused `.local-tools/artifacts/` on the same host.
  Verify the receipts before restarting. Keep this store separate from tool caches.
  Treat diffs and all free text as untrusted, potentially sensitive evidence.
* Cleanup inventories only the exact execution UUID label, removes matching
  containers before networks and checks for leftovers. After a crash use
  cleanup with the workspace UUID. A failed cleanup requires operator review.
  Each workspace admits up to ten retained executions. An additional
  execution fails closed. The CLI rejects discard or purge for issue-linked
  workspaces. Keep execution evidence for historical verification and use
  [retention preview](RETENTION.md) for retired scratch metadata.

Docker cannot guarantee hostile multi-tenant isolation. Use a clean dedicated
daemon with verified images, no injected credentials or custom plugins, and
operator-only artifact ACLs. Review daemon, DNS, bridge and host configuration
before enabling untrusted workloads.

## Measured isolation

The [Docker run](../evaluation/DOCKER_VERIFICATION.md) checked both the network-disabled
probe and a running database-backed candidate. Writes under /app and the
source mount failed. Scratch writes succeeded. The private database answered
and an external route check returned ENETUNREACH. The evaluator file was
absent from the candidate and matched the checkout in the read-only evaluator.

Separate offline probes using the controller's restricted runner measured CPU
throttling, a kernel refusal at 128 tasks and a Docker-confirmed memory kill
at the 512 MiB limit. The timeout probe finished in 10.609 s including cleanup
for a 10 s deadline. The final execution-label inventory contained no containers,
networks or volumes. All six Compose services remained healthy until teardown.

An INFRASTRUCTURE_ERROR with docker_cli_missing, null exit code and cleanup
unneeded means the controller failed before creating Docker resources.
It provides no evidence of timeout termination or scoped Docker cleanup.
