# Install and run ResolveOS

[Documentation](../README.md) · [Project overview](../../README.md)

**Ordinary startup.** Leave inference, metered resume and publication disabled. Use a Git clone for revision-aware execution. Extracted source without Git metadata reports `unversioned`.

In Operations, check schema `0007`, the provider and the policy suffix on the active worker. A demo should show `provider_disabled` on dispatch and an available tracking worker. See [worker operations](../operations/WORKER_OPERATIONS.md) if the API and worker disagree.

Use a private Windows workstation with PowerShell, Git, Python 3.12, uv, Docker Desktop with Linux containers and Chrome. Verified here with Python 3.12.13, uv 0.10.12, Linux engine 29.10.1 and Chrome 158.0.8127.109. Linux users can run the same Python modules via `.venv/bin/python` and Compose with a local Linux daemon. This pass did not cover a Linux desktop. Allow public package, image and pinned embedding downloads. No provider or GitHub credential is needed.

## Clean installation

Use a new trusted checkout and unused ports. Enter a reviewed local repository path, bundle or approved clone URL when prompted. If already in a clean clone, skip the first three commands. Use a Git checkout for the evaluator so it can record the revision. Stop if any step fails. The blank `.env.example` must be present.

```powershell
$source = Read-Host 'Repository path, bundle or URL'
git clone --no-hardlinks "$source" ResolveOS-demo
Set-Location ResolveOS-demo
git status -sb
docker info --format '{{.OSType}}'
docker compose version
uv sync --locked --group semantic --group ui --group browser --python 3.12
uv lock --check
$py = '.\.venv\Scripts\python.exe'
& $py scripts/dev_env.py
& $py scripts/crm_env.py
& $py -m resolveos.memory prepare
```

The generators exclusively create private files. Do not copy development secrets. The pinned model needs 384 dimensions. Use 5432 and 55432 for ResolveOS, 55434 and 55433 for CRM, and 8000, 8100 and 8080 for the API, CRM HTTP and UI. The test ports are for the regression suites only.

```powershell
$crm = @('compose','-p','crm-demo','--env-file','.env.crm','-f','compose.crm.yaml')
docker compose -p ros-demo --profile tools --profile test config --quiet
docker @crm --profile tools --profile test --profile build config --quiet
docker compose -p ros-demo up -d --wait db
docker @crm up -d --wait crm-db
docker compose -p ros-demo build api
docker @crm build crm runner evaluator
docker compose -p ros-demo run --rm -T migrate
docker compose -p ros-demo run --rm -T migrate alembic check
docker compose -p ros-demo exec -T db psql -U resolveos_owner -d resolveos -c "select version_num,extversion from alembic_version cross join pg_extension where extname='vector'"
docker @crm run --rm -T crm-admin migrate
docker @crm run --rm -T crm-admin seed
docker @crm up -d --wait crm
& $py -m evaluation_fixtures.ui.operator create-demo --instance studio
```

The expected schema is 0007 with pgvector 0.8.7. Seed only a new CRM. The operator prepares a second randomly named ResolveOS database with generated accounts, controlled decisions, real synthetic CRM observations and protected Linux execution. Expect several minutes. A fresh seed includes two additional lesson histories after the original eight issues. The tour shows an earlier eight-issue seed. Never use an evaluator directory as a memory source.

## Present the existing Studio

For the [three local videos](EVALUATION_GUIDE.md), use `python app.py --videos` or open `docs/assets/demo/index.html` directly. Playback needs neither Docker nor a login.

After the one-time setup, start Docker Desktop. Open [app.py](../../app.py) in VS Code and click **Run Python File**, or run `python app.py` from the repository root. The launcher uses the project's virtual environment, starts a private local API and UI, and signs in to the dashboard in Chrome with the saved synthetic admin account.

Use `python app.py --role requester` to show customer intake. The other profiles are `admin`, `engineer`, `stakeholder` and `peer`. For the empty sign-in form use `python app.py --login`. See the [role and login guide](BROWSER_GUIDE.md#sign-in-as-the-right-person) for the generated credentials and expected access.

Studio uses the existing database. You can leave another Studio session open. The launcher leaves existing workers alone and keeps live inference and publication disabled. Use the [three-terminal setup](#start-three-terminals-in-the-same-checkout) to start a separate tracking worker.

For the guided tour, run `python app.py --tour` or double-click [Show-ResolveOS.cmd](../../scripts/Show-ResolveOS.cmd) on Windows.

Keep the console open. Each chapter opens in a new tab. Close that tab to return to the guide.

| Show | What to explain |
|---|---|
| Workspace and intake | Start with the decision queue. Open a blank issue to show what a requester can report. |
| Collection discrepancy | Read the complaint. Compare the failed candidate with the supplied correction and inspect the protected Docker results. These are recorded controlled attempts. |
| Product requirements | Compare the productivity revisions. Open the download-access case to see both stakeholder positions. |
| Ownership and evidence | Follow the requirement to the dependent tickets. Open ResolveBench to explain the limits of the recorded results. |

The guide submits no edits or decisions. The underlying application is interactive. Changes you choose to submit persist in Studio. Keep the account file off screen. Close the private Chrome window to stop the temporary servers. Reopen the launcher if the session expires.

Use the applicable headless Chrome check from the repository root. The final command checks for the player and all three media files without launching Chrome.

```powershell
python app.py --check
python app.py --tour --check
python app.py --login --check
python app.py --role engineer --check
python app.py --videos --check
```

If the Studio database is stopped, the launcher can start one matching PostgreSQL container from this checkout. If the container is missing or ambiguous, start the original database using its existing Compose project. Never reseed an existing Studio to fix a startup error.

## Start three terminals in the same checkout

Run one command per terminal. The API uses the restricted role. The worker can track and remind. The UI uses the API and clearly labels this profile.

```powershell
.\.venv\Scripts\python.exe -m evaluation_fixtures.ui.operator api --instance studio
.\.venv\Scripts\python.exe -m evaluation_fixtures.ui.operator worker --instance studio
.\.venv\Scripts\python.exe -m resolveos.ui --demo
```

Check readiness, then open the app. Inspect Operations for a fresh worker pulse and open a ticket dependency. The temporary login is valid for at most an hour.

```powershell
Invoke-RestMethod http://127.0.0.1:8000/health/live
Invoke-RestMethod http://127.0.0.1:8000/health/ready
Invoke-RestMethod http://127.0.0.1:8100/health/ready
(Invoke-WebRequest -UseBasicParsing http://127.0.0.1:8080/login).StatusCode
Test-Path -LiteralPath .local-tools\ui\studio\accounts.json
```

Only view the last line privately. Substitute `owner`, `engineer` or `stake` for another synthetic role. To create your own team on the separate main database, use the secure prompt below. Run the normal API from [the deployment guide](DEMO_RUNBOOK.md) instead of the demo API. Keep the team out of fixture workflows.

```powershell
docker compose -p ros-demo run --rm migrate resolveos bootstrap --name "Review Team" --slug review-team --email evaluator@example.org --full-name "Demo Evaluator"
```

### Running alongside an existing studio

To run a second checkout alongside an existing studio, use alternate ports, independent volumes and fresh local credentials. Set these variables **before Compose and in each new preview terminal**. Use `ros-accepted` and `crm-closure` in place of the two project names above. Reuse only trusted images built from unchanged inputs. Leave the original studio running. Use `preview` in place of `studio` for all operator commands, and this UI launch command.

```powershell
$env:RESOLVEOS_DEMO_DB_PORT='56432'
$env:RESOLVEOS_DEMO_CRM_DB_PORT='56435'
$env:CRM_PORT='56435'
$env:RESOLVEOS_DEMO_CRM_PORT='18101'
$env:RESOLVEOS_DEMO_API_PORT='18001'
$env:RESOLVEOS_DEMO_UI_PORT='18081'
.\.venv\Scripts\python.exe -m resolveos.ui --demo --port 18081 --api-port 18001
```

Check [preview](http://127.0.0.1:18081), [API](http://127.0.0.1:18001/health/ready) and [CRM](http://127.0.0.1:18101/health/ready). The port overrides above are for the fixture operator and browser. Ordinary native application configuration and test cluster ports are unchanged.

## Verification

In the standard setup, run against dedicated test clusters. Do not aim a new clone at occupied test ports. Use an existing studio for read-only capture. Use a fresh preview only for the exercise that writes reports and decisions.

```powershell
docker compose -p ros-demo up -d --wait test-db
docker @crm up -d --wait crm-test-db
$run = ".local-tools/evidence/bench-" + [guid]::NewGuid().ToString('N')
$env:RESOLVEOS_ARTIFACTS = Join-Path (Get-Location) "$run/receipts"
$py = '.\.venv\Scripts\python.exe'
& $py -m ruff check .
& $py -m ruff format --check .
& $py -m mypy --strict src/resolveos sample_crm/collection_crm sample_crm/diagnose.py
& $py -m evaluation_fixtures.final.runner software --output "$run/software.json"
& $py -m evaluation_fixtures.final.runner contracts --output "$run/contracts.json"
& $py -m evaluation_fixtures.final.runner protected --output "$run/protected.json"
& $py -m evaluation_fixtures.final.runner browser --suite capture --output "$run/browser.json"
# Only from a fresh preview with matching ports
& $py -m evaluation_fixtures.final.runner browser --suite exercise --output "$run/exercise.json"
```

Select a profile with `contracts --scenario S3` or `protected --scenario S5`. A selected case runs its backing suites including controls. Reports are exclusive-create. Use a fresh output filename each time. A blocked or incomplete check returns nonzero. See [recorded outcomes](../FINAL_EVALUATION.md) for comparison. Never start a live run in a fresh clone with an empty ledger.

## Stop and recover

Stop the UI, worker and API with Ctrl+C in their own terminals after work drains. Check project names with `docker compose ls`. For the default fresh installation use the following commands from the setup shell.

```powershell
docker @crm --profile test stop crm crm-db crm-test-db
docker compose -p ros-demo --profile test stop db test-db
```

Leave the named volumes and ignored account directory intact. On restart start the same database services and CRM with the same projects, then launch the three processes. Skip generation, seed and create-demo. Sign in again. Never reset a shared cluster or change filesystem ACLs to make tests pass.

* A missing model or checksum error requires the pinned prepare command and trusted files. Keyword reads may be degraded.
* A failed migration requires inspecting the owner connection and existing schema before retrying. A failed seed can leave a dedicated partial database. Preserve it for diagnosis. Do not reuse its name or reset another instance.
* A forbidden page requires the correct profile, tenant and disclosure. After rate limiting, wait for the window. Keep the numeric host spelling consistent.
* If Docker is unavailable stop protected work. Never run a candidate on the host. Check the approved export and local images. If the worker looks idle, inspect due times, enabled kinds, leases and its pulse.
* With inference disabled, messages, evidence, approval and tracking persist. No reply is generated. A queued response is not a new generation.

## Authorized operation

The synthetic preview and studio cannot dispatch. In a **normal native** instance use the restricted database URL, `uv run --locked --all-groups resolveos serve`, `uv run --locked --all-groups python -m resolveos.flow --org $org --serve` and `uv run --locked --all-groups python -m resolveos.ui` in separate terminals. Use the settings from [the API guide](DEMO_RUNBOOK.md). Start without inference. Set `RESOLVEOS_FLOW_AUTO_ORG` to the authorized synthetic organization before API startup for automatic tracking. A reporter creates an issue in ordinary language. A team administrator assigns an owner. No one must supply a diagnosis.

Only after separate provider approval, renewed verified capacity, approved synthetic scope, authorized Free credential in the ignored environment, offline preflight and an operator-selected issue, use the [provider instructions](../intelligence/LLM_CONFIGURATION.md). Never initialize accounting in the clone. Use the original trusted checkout with the existing absolute ledger. Set the same options in the native API and worker. Use a confirmed Free plan, provider groq_free, model groq-multi-v1, live evaluation enabled, synthetic only, organization and CRM organization bound to that tenant. Supply explicitly approved campaign ceilings and original absolute ledger in RESOLVEOS_LLM_OPTIONS. No key belongs in that JSON. Never reuse an exhausted campaign. Run this offline check with the newly authorized limits from the trusted checkout. Stop if any prerequisite fails.

```powershell
uv run --locked --group semantic python -m evaluation_fixtures.agent.live --preflight --campaign $campaign --calls $calls --tokens $tokens
```

* Set RESOLVEOS_FLOW_RESUME=true, RESOLVEOS_FLOW_CAMPAIGN to the same approved campaign and RESOLVEOS_FLOW_INVESTIGATION_ISSUE to the operator-approved issue. Enable RESUME alongside TRACK and REMIND. Set RESOLVEOS_FLOW_TIMEOUT above the active model segment, for example 720 seconds for a 600-second budget. The API and worker must use identical policy. For engineering only, enroll the matching organization and independently approved CRM digest using [the repair instructions](../engineering/REPAIR_WORKFLOW.md) and choose RESOLVEOS_FLOW_REPAIR_PROFILE for the authorized coverage. The server checks these conditions before dispatch. No generic synthetic history should be made eligible for live spending.
* The assigned staff owner opens the conversation and confirms **Start investigation**. An HTTP 202 indicates a durable job. Read the timeline and Operations for actual progress. For a private question the owner inspects the wording and chooses **Share question with reporter**. The reporter can save one bound answer. When authorized, the worker resumes the existing thread. The agent cannot approve its own consequential actions.
* When a current evidence-backed classification agrees with a completed handoff, the assigned owner can confirm the proposed product or engineering continuation. Check remaining capacity and specific authority **before** confirmation. A second segment is a separate run on that issue and can need separate approved budget. Operational outcomes remain available to the owner. Changes of context require fresh assessment. No automatic PR, publication or merge follows.
* In Product, review current evidence, version, criteria, dependencies and metrics. Resolve conflicts with the designated authority. Require a current human decision before validating and releasing a plan. `--cases productivity` in the live driver now runs full product discovery separately and stops at any necessary human gate. Its disposable graph cannot supply durable human approval. Use the persistent application for follow-through.
* For engineering, inspect the candidate and protected receipts under **Engineering → Review & publication**. An independent staff reviewer must approve the exact live candidate. The responsible staff member can use **Ownership → Bind delivery target** to link the approved verification. The trusted operator still runs [isolated execution](../engineering/REPAIR_WORKFLOW.md) outside the browser. For a separately authorized, one-shot synthetic deployment run the following from a restricted native operator terminal. Supply the authorized IDs and full verified digest. This is outside routine browser operation.

```powershell
& $py -m resolveos.flow --org $org --issue $issue --actor $operator --isolated $candidate
```

The controller creates a fresh internal Docker network and disposable CRM resources, checks the exact workspace and approved profile, then cleans up. A successful delivery record needs the fresh receipt, matching pinned images and checks, current authority and a still-valid target. A failed command or an interrupted deployment requires reconciliation. Never infer success from a timeout. The service leaves business validation to the responsible team. Record actual outcome and regression evidence, request reporter confirmation in Ownership and have an administrator evaluate closure. Never promote an unresolved or disputed result. No actual live deployment or human confirmation was available in this review.
