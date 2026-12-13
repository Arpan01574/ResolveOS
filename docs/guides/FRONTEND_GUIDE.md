# Run ResolveOS locally

[Documentation](../README.md) · [Project overview](../../README.md)

For an existing Studio, start with the [browser guide](BROWSER_GUIDE.md). Run `python app.py` for the admin dashboard, `python app.py --login` to sign in manually or `python app.py --videos` for local playback. The separate setup below is for the fixed-port services.

The local demo disables model calls. An administrator can assign a new issue through Ownership, then use the conversation to inspect current availability. The [authorized native setup](INSTALLATION.md#authorized-operation) adds **Start investigation** for the enrolled owner and individual **Share question with reporter** actions. No browser secret or manual approval hash is required.

For first-time setup and separate test ports, follow [installation](INSTALLATION.md). A fresh demo includes ten example issues with a reviewed resolution and a reopened history. The [recorded walkthrough](../../README.md#demo-videos) uses a studio with eight issues. Do not reseed a populated database.

Use Windows PowerShell from the repository root. The commands assume the existing private development configuration described in [Development](../engineering/DEVELOPMENT.md), [the CRM guide](../engineering/DEFECT_ENVIRONMENT.md) and [Operations](../operations/OPERATIONS.md). Use the ignored project environment files. Groq and GitHub credentials are unnecessary. Keep Docker Desktop in Linux-container mode. Never run candidate source on the host.

## Prepare

Install uv on PATH. Python 3.12, the existing databases' matching development passwords, the local CRM credentials and a valid application JWT configuration are prerequisites. See [the demo runbook](DEMO_RUNBOOK.md) for the existing backend setup. The browser checks use installed Chrome. Use `--channel msedge` for local Edge.

```powershell
$uv = 'uv'
& $uv --cache-dir .local-tools/cache/uv sync --locked --all-groups
docker compose -p ros-ui up -d --wait db test-db
$crm = @('compose','-p','crm-ui','--env-file','.env.crm','-f','compose.crm.yaml')
docker @crm build crm runner evaluator
docker @crm up -d --wait crm-test-db
docker @crm run --rm -T crm-admin migrate
docker @crm run --rm -T crm-admin seed
docker @crm up -d --wait crm
```

Use the CRM seed command on the fresh synthetic cluster. If ports 5432, 55432–55434 or 8100 are occupied, identify the running project before starting a second one. Do not seed a shared CRM. To prepare the optional local embedding model follow [Development](../engineering/DEVELOPMENT.md). Keyword search works without model weights.

## Create a dedicated showcase once

```powershell
.\.venv\Scripts\python.exe -m evaluation_fixtures.ui.operator create-demo --instance studio
```

The operator creates a random `resolveos_ui_*` database on loopback port 5432, applies Alembic through head 0007 using the owner and populates synthetic accounts via trusted fixture setup. It imports CRM policy, runs the scripted product conversation against the real synthetic CRM, releases tickets, tracks a dependency, records an operational delivery and executes the engineering recovery through Docker. The final engineering packet must have ordered reproduced, failed and passed receipts and a valid candidate. The script checks the original CRM snapshot. Allow time for real protected execution. The synthetic workload is isolated from ordinary ResolveOS data. A database already prepared under the same instance name must be reused. No reseed, drop or reset runs on ordinary startup.

## Start the three processes

Open three PowerShell terminals in the repository root and run one command per terminal. If you already started those exact services, open the frontend directly. The quick launcher uses temporary ports.

```powershell
.\.venv\Scripts\python.exe -m evaluation_fixtures.ui.operator api --instance studio
.\.venv\Scripts\python.exe -m evaluation_fixtures.ui.operator worker --instance studio
.\.venv\Scripts\python.exe -m resolveos.ui --demo
```

The API uses the restricted application role on the dedicated database, a per-start JWT secret, disabled model inference and disabled publication. The worker serves TRACK and REMIND only. The separate NiceGUI process needs no environment file. Open [the frontend](http://127.0.0.1:8080) using the numeric loopback address. For existing non-demo application data use your normal authenticated API at 8000 and omit `--demo`. The demo cannot dispatch inference. An enrolled owner on a separately authorized native instance can request a worker investigation. Start a normal backend and worker using [Operations](../operations/OPERATIONS.md) and [Worker operations](../operations/WORKER_OPERATIONS.md). Do not pair normal users with a scripted provider.

## Sign in and demonstrate

Use the [account table](BROWSER_GUIDE.md#sign-in-as-the-right-person) to match a role to its generated login. Keep the account file private. In fixed-port mode use the browser login form.

Use separate browser profiles for simultaneous roles. The account menu signs out.

|Account key|Journey|
|---|---|
|admin|Open Collection dashboard discrepancy → Engineering. Inspect the first failed attempt, the revised diff, controller checks, scripted review and local publication preview. Return to Reconcile weekly totals to answer a real pending clarification.|
|engineer|Open Improve agent productivity → Product. Compare v1 with v2. Inspect the baseline source, requirements, alternatives and linked tickets. Follow Ownership to the prerequisite, then open Notifications.|
|admin|Open Evening calling restrictions to inspect the recorded disposition and compare the policy with the actual diagnostic. Confirm the handoff and leave the calling rule intact.|
|stake|Open the disclosed Service team reporting pilot. The reviewer can review only explicitly released revisions under their current appointment.|
|admin|Open Customer download access and compare attributed statements. Select a position, review the replacement requirement, provide a reason and create a revision. Use the Operations pilot for an exact-revision decision.|
|owner|Open Validate the reporting guide → Ownership. Give a focused validation response. With a resolved response the admin can check eligibility and close. The requester can reopen with evidence.|
|peer|Check that another requester cannot read these reports.|

The application persists changes across restarts. A completed decision removes the pending action. Use a fresh preview for tests that modify data. The demo uses scripted decisions, supplied repairs and synthetic validation. It makes no live model calls and publishes no changes.

Compare the [ownership view](../assets/screenshots/owner.png), [mobile approval form](../assets/screenshots/mobile-approval.png) and [delivery checks](../assets/screenshots/delivery.png) with the [browser permissions](../evaluation/UI_COVERAGE.md).

## Verify in isolation

Use a separate `preview` instance for mutating exercises. Stop the three local processes you started with Ctrl+C before switching the active instance. Repeat the demo creation and startup commands above with `--instance preview` on the operator commands. Run exercise once on a fresh preview, followed by measure. The load test creates 125 peer issues. Chrome is headless. No credentials or browser storage states are written to screenshots.

```powershell
.\.venv\Scripts\python.exe -m evaluation_fixtures.ui.browser exercise --instance preview
.\.venv\Scripts\python.exe -m evaluation_fixtures.ui.browser measure --instance preview
.\.venv\Scripts\python.exe -m pytest -q -ra evaluation_fixtures/ui/test_components.py
.\.venv\Scripts\python.exe -m pytest -q -ra tests sample_crm/tests evaluation_fixtures/ui/test_components.py
```

On the clean studio instance use the following read-only showcase capture. It opens the approval dialog and dismisses it.

```powershell
.\.venv\Scripts\python.exe -m evaluation_fixtures.ui.browser capture --instance studio
```

For only the optional UI without browser tooling use `uv sync --locked --group ui`. For runtime and browser testing keep all groups installed. An existing system uv may replace the explicit executable and cache flags. Do not sync out an optional group while a running process depends on it.

## Troubleshoot

* Check `Invoke-RestMethod http://127.0.0.1:8000/health/ready` and verify the API instance matches the local accounts file. A worker heartbeat appears under Operations for admins.
* A restart expires existing browser sessions. Sign in again. After repeated failed or automated logins allow the 60-second login window to clear. Do not disable rate limits.
* Use the same host spelling throughout. Host, origin and websocket checks reject aliases and remote forwarding. A missing socket leaves the shell offline.
* A stale decision requires opening the latest record. If submission times out, verify its current state before retrying.
* A missing Docker image, unavailable CRM service or changed baseline stops the demo seed. Check the real prerequisites and preserve diagnostics. Live calls, remote publication, unattended retries and direct host execution are outside this flow.
* Keep `.local-tools/ui` private. It contains generated local passwords, instance metadata and evidence. Do not publish or back it up with a source archive.
