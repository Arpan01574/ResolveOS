"""One local operator entry point. Subprocesses isolate the existing fixture runners."""

import argparse
import asyncio
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic
from uuid import UUID

from .contracts import CASES, SUITES, Status, grade

ROOT = Path(__file__).resolve().parents[2]


def digest(paths):
    h = hashlib.sha256()
    for p in sorted(paths):
        h.update(p.relative_to(ROOT).as_posix().encode() + b"\0" + p.read_bytes())
    return h.hexdigest()


def version():
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()

    return dict(
        commit=git("rev-parse", "HEAD"),
        source_dirty=bool(
            git(
                "status",
                "--porcelain",
                "--",
                "src",
                "tests",
                "evaluation_fixtures",
                "sample_crm",
                "migrations",
                "pyproject.toml",
                "uv.lock",
            )
        ),
        fixture_sha256=digest(
            p for p in (ROOT / "evaluation_fixtures").rglob("*") if p.suffix in (".py", ".json")
        ),
        prompt_sha256=digest([ROOT / "src/resolveos/agent/prompt.py"]),
    )


def decode(name, stdout):
    if name in ("tests", "continuation"):
        result = re.search(r"(\d+) passed", stdout)
        if not result:
            raise ValueError("Missing test summary")
        return dict(
            passed=int(result[1]), skipped=sum(map(int, re.findall(r"(\d+) skipped", stdout)))
        )
    if name in ("capture", "exercise"):
        if "Browser " not in stdout:
            raise ValueError("Missing browser")
        return dict(checks=stdout.splitlines())
    if name == "output":
        size = re.search(r"retained bytes per stream (\d+) scoped cleanup confirmed", stdout)
        if not size:
            raise ValueError("Missing stream probe")
        return dict(bytes_per_stream=int(size[1]), cleanup="clean")
    if name == "crm":
        rows = [json.loads(line) for line in stdout.splitlines() if line.startswith("{")]
        if len(rows) != 7:
            raise ValueError("Incomplete controller output")
        return dict(executions=rows)
    # Some runs emit one-line diagnostic records before the terminal JSON.
    # Use only the final top-level object, never an embedded log field.
    start = stdout.rfind("\n{")
    data = json.loads(stdout[start + 1 :])
    if not isinstance(data, dict) or not data:
        raise ValueError("Missing suite data")
    if name == "agent":
        data["classification"] = grade(data["records"])
    return data


def select(mode, scenario, suite):
    available = SUITES[mode]
    if suite and suite not in available:
        raise ValueError("Unknown suite for mode")
    if scenario and CASES[scenario].held_out and mode not in ("live", "acceptance"):
        raise ValueError("Held-out intelligence cases cannot use scripted substitutes")
    if mode == "browser" and not suite:
        raise ValueError("Choose capture or exercise explicitly")
    result = {
        k: v
        for k, v in available.items()
        if (not suite or k == suite) and (not scenario or k in CASES[scenario].suites)
    }
    if available and not result:
        raise ValueError("No suite for that scenario and mode")
    return result


def execute(name, command):
    before = monotonic()
    print("Starting", name, flush=True)
    env = {**os.environ, "PYTHONUTF8": "1"}
    if name in {"tests", "continuation", "flow", "guard", "engineering", "product"}:
        # A different Windows user may own the default pytest temp root.
        base = ROOT / ".local-tools" / "cache" / "bench"
        base.mkdir(exist_ok=True, parents=True)
        owned = tempfile.mkdtemp(prefix="bench-", dir=base)
        env.update(TEMP=owned, TMP=owned, TMPDIR=owned)
        cache = Path(owned).relative_to(ROOT) / "pytest"
        env["PYTEST_ADDOPTS"] = f"-o cache_dir={cache.as_posix()}"
    result = subprocess.run(
        [sys.executable, "-m", *command.split()],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf8",
        errors="replace",
        env=env,
    )
    report = dict(
        suite=name,
        seconds=round(monotonic() - before, 3),
        exit_code=result.returncode,
        status=Status.FAILED if result.returncode else Status.PASSED,
    )
    try:
        data = decode(name, result.stdout)
        report["measurements"] = data
        if result.returncode == 0 and data.get("skipped"):
            report["status"] = Status.PARTIAL
    except (ValueError, KeyError, TypeError) as error:
        print(name, "unreadable summary", type(error).__name__, flush=True)
        if not result.returncode:
            report["status"] = Status.INCONCLUSIVE
    if "PermissionError: [WinError 5]" in result.stdout + result.stderr:
        report["blocker"] = "Windows filesystem access denied during execution"
        if result.returncode:
            report["status"] = Status.BLOCKED
    if report["status"] != Status.PASSED and "blocker" not in report:
        report["blocker"] = "Review individual suite locally. Raw diagnostics are excluded."
        print("Check locally:", sys.executable, "-m", command, flush=True)
    print(name, report["status"], report["seconds"], flush=True)
    return report


def live(args):
    """Use a bound application case for owner dispatch or live receipt import."""
    if getattr(args, "scope", None):
        from .scoped import operate

        return asyncio.run(operate(args))
    if not args.authorize_free_dashboard:
        return dict(
            suite=args.scenario,
            status=Status.BLOCKED,
            started=False,
            blocker="No explicit authorization. No live attempt.",
        )
    if not args.confirm_free_plan or not args.confirm_synthetic_scope or args.scenario != "S1":
        raise ValueError("Requires confirmed Free plan, S1 and approved synthetic scope")
    ledger = (ROOT / ".resolve_cache/groq.sqlite3").resolve()
    if (
        not ledger.is_file()
        or not args.ledger
        or Path(args.ledger).resolve() != ledger
        or not Path(args.ledger).is_absolute()
    ):
        raise ValueError("Existing approved absolute ledger required")
    if not args.campaign or not args.calls or not args.tokens:
        raise ValueError("Supply actual campaign and approved ceilings")
    from resolveos.sandbox.workspace import digest as baseline_digest
    from resolveos.sandbox.workspace import snapshot

    if os.environ.get("RESOLVEOS_ENGINEERING_BASELINE") != baseline_digest(snapshot()):
        raise ValueError("Independently approve and set the CRM digest first")
    from resolveos.agent.gateway import Config

    if not Config().groq_key:
        raise ValueError("No private key configured")
    from resolveos.sandbox.profiles import IMAGES

    if (
        subprocess.check_output(["docker", "info", "--format", "{{.OSType}}"], text=True).strip()
        != "linux"
    ):
        raise ValueError("Linux daemon required")
    for image in IMAGES:
        subprocess.run(["docker", "image", "inspect", image], check=True, stdout=subprocess.DEVNULL)
    command = [
        sys.executable,
        "-m",
        "evaluation_fixtures.agent.live",
        "--campaign",
        args.campaign,
        "--calls",
        str(args.calls),
        "--tokens",
        str(args.tokens),
    ]
    if subprocess.run([*command, "--preflight"], cwd=ROOT).returncode:
        return dict(
            suite="S1", status=Status.BLOCKED, started=False, blocker="Local preflight denied"
        )
    result = subprocess.run(
        [*command, "--live", "--confirm-free-plan", "--repair", "dashboard"], cwd=ROOT
    )
    return dict(
        suite="S1",
        status=Status.INCONCLUSIVE,
        exit_code=result.returncode,
        blocker="Review live driver trace, ledger and receipts before adjudication",
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=SUITES)
    parser.add_argument("--scenario", choices=CASES)
    parser.add_argument("--suite")
    parser.add_argument(
        "--scope", type=Path, help="Private per-case authorization under .resolve_cache"
    )
    op = parser.add_mutually_exclusive_group()
    op.add_argument("--receipt-run", type=UUID)
    op.add_argument("--confirm-binding")
    parser.add_argument("--approve-case", type=UUID)
    parser.add_argument("--authorize-free-dashboard", action="store_true")
    parser.add_argument("--confirm-free-plan", action="store_true")
    parser.add_argument("--confirm-synthetic-scope", action="store_true")
    parser.add_argument("--campaign")
    parser.add_argument("--ledger")
    parser.add_argument("--calls", type=int)
    parser.add_argument("--tokens", type=int)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not __debug__ or Path.cwd().resolve() != ROOT:
        parser.error("Use the checkout root with assertions enabled")
    if args.scope and (args.mode != "live" or not args.scenario or args.authorize_free_dashboard):
        parser.error("Use live with a single explicitly scoped case")
    if (args.approve_case or args.receipt_run or args.confirm_binding) and not args.scope:
        parser.error("Missing operator scope")
    if args.authorize_free_dashboard and (args.mode != "live" or args.scenario != "S1"):
        parser.error("Live authorization requires live mode and explicit S1")
    try:
        suites = select(args.mode, args.scenario, args.suite)
    except ValueError as err:
        parser.error(str(err))
    metadata = version() | dict(
        utc=datetime.now(UTC).isoformat(),
        mode=args.mode,
        scenario=args.scenario,
        model=None,
        provider_requests=0 if args.mode != "live" or not args.authorize_free_dashboard else None,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    rows = []
    with args.output.open("x", encoding="utf8") as f:
        if args.mode in ("live", "acceptance"):
            for key in [args.scenario] if args.scenario else CASES:
                if args.mode == "live":
                    args.scenario = key
                    rows.append(live(args))
                else:
                    rows.append(
                        dict(
                            suite=key,
                            status=Status.BLOCKED,
                            started=False,
                            blocker="Independent live evidence and human validation required",
                        )
                    )
        for name, command in suites.items():
            rows.append(execute(name, command))
        if args.scope:
            metadata.update(
                provider_requests=sum(r.get("requests", 0) for r in rows),
                model=rows[0].get("models"),
            )
        json.dump(dict(**metadata, results=rows), f, indent=2)
        f.write("\n")
    counts = {s.value: sum(r["status"] == s for r in rows) for s in Status}
    print(args.mode, "assigned", len(rows), "|", counts, "|", args.output)
    return int(any(r["status"] != Status.PASSED for r in rows))


if __name__ == "__main__":
    sys.exit(main())
