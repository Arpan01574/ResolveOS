# ResolveCore provider configuration

[Documentation](../README.md) · [Decision checks](../evaluation/AGENT_EVALUATION.md)

**Inference is disabled by default.** Use the demo without credentials. To enable a provider, authorize the organization, synthetic sources, model profile and spending limits before configuring the API and worker. Store credentials privately.

```powershell
uv run --locked python -m resolveos.agent provider-check
```

This command checks local configuration. Authentication, model access and provider capacity require separate checks. Keep the studio and preview offline. See [installation](../guides/INSTALLATION.md) for the native operator path.

## Groq readiness and accounting

The process environment takes precedence over the ignored `.env` for `GROQ_API_KEY`. Restart the scoped API and worker together after a change. Both must use the same model profile, issue scope, campaign and absolute ledger path. Administrators can inspect local configuration, catalog status, recent responses, remaining balances and the engineering preflight on the evaluation page. A previous authentication receipt applies only to the matching credential.

[Groq limits](https://console.groq.com/docs/rate-limits) and [project restrictions](https://console.groq.com/docs/projects) can differ from the local estimate. ResolveOS pools rolling usage by model across keys in the shared ledger. Preserve that ledger when rotating a credential or moving a worker. Campaign ceilings apply separately. A catalog request counts even if it fails.

Each remote reservation, including hosted screening and retries, consumes a request slot. Local scans use a separate table in the same ledger.
Campaign token accounting retains at least the full input plus output
reservation even after a cheaper response. Rolling model accounting separately
uses reported usage when present. Preserve the ledger. Bounded waits for
local minute limits and observed provider limits must fit the active deadline.
See [authorized evaluation](../guides/DEMO_RUNBOOK.md) for the isolated repair mode,
secondary investigation route and no-tool clarification probe.

For engineering, consult the [task allocations](MULTI_MODEL.md) and
[preflight instructions](../guides/DEMO_RUNBOOK.md). The generic default run limits
are insufficient for the protected repair path. Use only authorized
per-run settings within the same overall campaign. Optional settings include
allocations by task, guard_revision, guard_policy and quota_wait_seconds.
The local preflight requires no key and performs no provider request.
For a daily block it reports each constrained model's remaining daily request
and unit balances, the required engineering allocation and the earliest local
UTC estimate across those constraints. Imported usage expires on its recorded
schedule. Individual calls roll off after 24 hours. A null time means that
waiting alone cannot satisfy a configured limit. A reported time assumes no
other usage. Check all constraints again before dispatch. The CLI does not
automatically retry or reserve capacity.

## Local Prompt Guard

The live profile supports `"guard_backend": "local"` in `RESOLVEOS_LLM_OPTIONS`. Without this setting the profile uses `"hosted"`. Both modes require screening. Choosing local keeps screening on CPU. Reasoning, safety assessment and independent review still send approved inputs to Groq.

Request access to [Meta’s official checkpoint](https://huggingface.co/meta-llama/Llama-Prompt-Guard-2-86M) and follow its license. Use a private read token through `hf auth login` or `HF_TOKEN` for preparation. From the repository root, choose a private directory outside the checkout and stop on any error.

```powershell
$env:RESOLVEOS_PROMPT_GUARD_CACHE = Join-Path $HOME '.cache\resolveos\prompt-guard'
uv sync --locked --group local-guard --group semantic --group ui --group browser
$py = '.\.venv\Scripts\python.exe'
& $py -m resolveos.agent.guard_assets
& $py -m evaluation_fixtures.agent.local_guard
& $py -m pytest -q evaluation_fixtures/agent/guard_integration.py
```

Preparation checks the five pinned files. Offline evaluation records its results beside the model directory. Only a passing receipt enables local screening. Keep the weights and receipt private. Revalidate after a model, library, classifier or policy change.

Set the same absolute cache path in both process environments. Add `guard_backend` to the existing authorized options on the API and worker, preserving the shared ledger and campaign. Use the synchronized interpreter or include `--group local-guard` with the other required groups when using `uv run`. Restart both processes and check the current dispatch preview. A local failure stops the action. Switching to hosted screening requires explicit configuration and a new capacity check.

## Linked investigation recovery and independent checks

Use a linked attempt only for an eligible recorded interruption. Preserve the original issue, actor, accepted evidence and accounting. The owner must confirm a fresh preview after generation and capacity checks. A provider limit expiring cannot resume a terminal run.

* **Evidence review.** Qwen checks each claim against the visible sources. The runtime assigns short keys to the original observations. Only cited sources can count as support. Every returned key must resolve to the current decision. Linked review supports JSON Object Mode with strict local validation and a bounded format retry. A disagreement blocks acceptance.
* **Reviewer controls.** The [focused checks](../../evaluation_fixtures/agent/reviewer.py) exercise both a supported and a contradictory quantity. Require a validated positive and an explicit negative finding. Missing support, refusal or invalid JSON cannot satisfy the negative control.
* **Investigation recovery.** Bind `RESOLVEOS_FLOW_RECOVERY_RUN` to the recorded escalation. Use the existing campaign and specify the authorized engineering campaign with `repair_campaign`. A daily retry requires a matching `RESOLVEOS_FLOW_DAILY_RETRY_RUN` and any previous recheck binding. Tool selection may gather evidence before classification.
* **Repair recovery.** For an eligible pre-candidate `invalid_evidence` escalation, use `repair_link` with `organization`, `issue`, `interrupted` and `previous_campaign`. Bind the campaign to `linked_repair_` plus the interrupted UUID without hyphens. Keep `protect_repair` enabled and leave unrelated recovery selectors unset.
* **Failed symbol lookup.** If the linked run stops at `no_progress` after two invalid symbol lookups and a refused duplicate, a separately authorized operator can add its UUID as `repair_link.source_failure`. Keep the original link and campaign. The owner must confirm the new preview. A recorded candidate, execution, stale evidence or prior follow-up blocks reuse. The ledger preserves the first run and charges the follow-up to the remaining balance.
* **Unsent source analysis.** A separate authorization may bind `repair_link.source_checkpoint` to the follow-up if its reasoning request exceeded the size limit before transmission. ResolveOS checks the unsent correlation, approved baseline, previous inspection and ownership chain. The model must reopen the symbol for a current citation. The same campaign pays for the new calls. A fresh preview and owner confirmation are required.

Engineering needs a separate preflight and owner confirmation. With revalidated source evidence and local screening, the preflight protects the campaign allocation for the full repair but checks rolling provider capacity for reproduction first. Each later action is admitted against its serialized request. Short-lived holds protect immediately required checks. An issued ticket remains charged even if its outcome is unknown.

A scoped worker can defer an unsent action until a local estimate or provider deadline. The job records the pending model, request size, context digest and eligibility time. A running worker must claim the due job in the same campaign. It checks ownership, permissions, evidence versions and configuration again before sending. A changed build requires a new owner confirmation where supported. Exhausted attempts and unresolved sends require operator review.

Use `RESOLVEOS_FLOW_CONTINUATION_RUN` only for an explicitly selected investigation with the same issue, owner and campaign. The owner preview distinguishes reauthorization of pending work from a fresh reassessment of prior reads. Neither option releases a patch or approves a requirement.

The [repair workflow](../engineering/REPAIR_WORKFLOW.md) describes protected execution and the independent review of the exact patch digest.

## Groq Free multi-model profile

This profile is opt-in for a designated organization containing only
reviewed synthetic data. It is available through Runtime, the API and
the operator CLI. The default remains disabled. Configuring Groq never
enables the OpenAI client. Check the organization plan in the
[Groq billing console](https://console.groq.com/docs/billing-faqs) first.
The adapter cannot force a paid account onto a free tier or inspect
its invoice. Do not enable it if the plan is unknown or chargeable.

Use one authorized key through GROQ_API_KEY. Keep secrets out of Git,
command arguments, logs and provider prompts. Use a private environment
or the ignored local .env for the application and disposable evaluations.
The CLI checks settings before requesting hidden input. It removes the
variable from its process before starting disposable fixtures. CI does
not supply this key. Do not export credentials to untrusted subprocesses.

| Variable | Required value or purpose |
|---|---|
| GROQ_API_KEY | The single authorized secret, distinct from OpenAI credentials |
| RESOLVEOS_LLM_PROVIDER | groq_free |
| RESOLVEOS_LLM_MODEL | groq-multi-v1, a pinned profile identity persisted on the run |
| RESOLVEOS_LLM_ORGANIZATION | Authorized synthetic organization UUID |
| RESOLVEOS_LLM_CRM_ORGANIZATION | Same UUID only when permitted to disclose synthetic diagnostic data |
| RESOLVEOS_LLM_LIVE_EVAL_ENABLED | true enables the external profile |
| RESOLVEOS_LLM_CONFIRM_FREE_PLAN | true after verifying the billing plan |
| RESOLVEOS_LLM_SYNTHETIC_ONLY | true attests that every visible source is approved synthetic material |
| RESOLVEOS_LLM_OPTIONS | Optional JSON object with host ledger, thresholds, budgets, routes and quota overrides |

All three flags are required. An operator assertion does not detect
private content automatically. Review the organization, retrieval sources
and role grants first. Runtime rechecks active permissions and scope.
Use the existing development generator for database and authentication
values. The example file is a list of variable names with empty values.

Replace the ledger placeholder with the approved absolute path on the operator host. Escape Windows backslashes in JSON or use forward slashes. Keep the ledger name
stable across process restarts and share its absolute path across workers.
Quotas are four integers in RPM, RPD, TPM and TPD order. Supplied values
override only those specific model entries. The remaining defaults,
calibration, compatible routes and budget semantics are documented in
[the model matrix and resource guide](MULTI_MODEL.md).

```json
{
  "ledger": "<absolute-path-to-existing-ledger>",
  "calls": 8, "tools": 8, "retries": 2, "seconds": 120,
  "scans": 32, "assessments": 3, "timeout": 25,
  "reserve": 0.10, "cache_seconds": 120,
  "routes": {"planning": "openai/gpt-oss-120b"},
  "quotas": {"openai/gpt-oss-safeguard-20b": [3, 100, 2000, 200000]}
}
```

Use provider-check to inspect local readiness without a network call.

Use [the operator runbook](../guides/DEMO_RUNBOOK.md) for an authorized preflight. A successful check leaves the ledger limits and human approval requirements intact.

The adapter sends approved context to the fixed Groq endpoint. Decisions use structured output. Safeguard responses require local validation and hosted Prompt Guard must return a valid score. Treat all responses as untrusted. No paid fallback, provider-hosted tools or image uploads are enabled.

## Separate OpenAI configuration

The optional OpenAI adapter requires its own authorization, price inputs and spending cap. It is independent of the Groq Free profile.

Run from the Git root in PowerShell. Supply an authorized model supporting the Responses API and strict structured output. Check the model's actual context window and input and output prices before entering them. Use a private terminal or a deployment secret manager. The snippet prompts for a masked key and leaves it in this process environment for child processes. Avoid shared shells, tracing and environment dumps.

```powershell
uv run --locked python -m resolveos.agent provider-check
$env:RESOLVEOS_LLM_PROVIDER = 'openai'
$env:RESOLVEOS_LLM_ORGANIZATION = Read-Host 'Approved organization UUID'
$env:RESOLVEOS_LLM_MODEL = Read-Host 'Approved Responses model ID'
$env:RESOLVEOS_LLM_CONTEXT_WINDOW = Read-Host 'Allowed context window in tokens'
$env:RESOLVEOS_LLM_INPUT_USD_PER_MILLION = Read-Host 'Input USD per million tokens'
$env:RESOLVEOS_LLM_OUTPUT_USD_PER_MILLION = Read-Host 'Output USD per million tokens'
$env:RESOLVEOS_LLM_MAX_COST_PER_RUN_USD = Read-Host 'Authorized USD cap for each run'
$key = Read-Host 'ResolveOS API key' -AsSecureString
$env:RESOLVEOS_LLM_API_KEY = [System.Net.NetworkCredential]::new('', $key).Password
Remove-Variable key
uv run --locked python -m resolveos.agent provider-check
```

For an approved synthetic CRM only, set `$env:RESOLVEOS_LLM_CRM_ORGANIZATION = $env:RESOLVEOS_LLM_ORGANIZATION`. This enables diagnostic data in provider input. Supply the separate demo credentials through the existing ignored .env.crm file. Only run on reviewed synthetic material. The adapter can transmit permitted issue text, retrieval snippets, IDs and observations off the machine. Regex checks have false positives and false negatives. Do not configure a provider for sensitive tenant data without a separate disclosure review.

OpenAI settings use the RESOLVEOS_LLM_ prefix. Environment variables override .env. The default CONTEXT_WINDOW is 64000, MAX_OUTPUT_TOKENS is 1200, TIMEOUT_SECONDS is 25 and MAX_RETRIES is 2. Provider-check validates settings locally. It cannot verify model access or price accuracy.

## OpenAI gateway contract and usage

The official Python SDK targets the fixed OpenAI endpoint. The adapter requests [Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs) through Responses text.format with a strict object schema and store=false. The model chooses one typed action. CALL_TOOL includes a name and JSON argument string which the backend revalidates. No native provider-hosted tools, arbitrary base URLs, proxy inheritance, redirects or untracked SDK retries are used. OpenAI endpoint compatibility and quality remain unverified.

The preflight count is a conservative estimate of UTF-8 bytes for the instructions, final input including tool schemas and memory, and response schema, plus 512 for framing and safety. Output is reserved in full. The estimator is intentionally independent of tokenizer downloads. Eligible technical context is assembled to fit the remaining capacity. Context rejection can trigger a single reduced-capacity attempt. Mandatory overflow stops execution.

Usage includes estimated input, reserved output, prompt version, provider, model, latency, response ID, and input, output, cached and reasoning counts when supplied. Prices are operator inputs. The reservation uses the two configured rates per million and remains charged to the internal budget after failure. The journal also estimates usage cost from reported totals where available. No cache discount is assumed. Missing counts and prices remain unknown. Reservations, timeouts and cancellation cannot guarantee an exact external invoice.

Authentication failures, refusals, incomplete output and malformed responses are separate categories. Network failures, timeouts and server errors may retry within budget. A rate-limit response with Retry-After stops automatic retry. No request or raw SDK exception is written to progress events. See [execution](../engineering/AGENT_EXECUTION.md) and [evaluation](../evaluation/AGENT_EVALUATION.md).
