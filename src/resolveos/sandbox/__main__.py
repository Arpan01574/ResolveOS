"""Operator-only commands. No user-facing HTTP execution surface."""

import argparse
import json
import sys
from pathlib import Path
from uuid import UUID

from pydantic import ValidationError

from .controller import exclusive, record, recover, run
from .docker import Infrastructure
from .profiles import SUITES
from .workspace import PATCH_LIMIT, Workspace, bounded


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m resolveos.sandbox", description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    create = commands.add_parser("create", help="Snapshot the approved CRM files")
    create.add_argument("--issue", type=UUID)
    for action in (
        "inspect",
        "files",
        "read",
        "search",
        "diff",
        "apply",
        "test",
        "result",
        "discard",
        "cleanup",
    ):
        sub = commands.add_parser(action)
        sub.add_argument("workspace", type=UUID)
        if action in ("read", "search"):
            sub.add_argument("term")
        if action in ("read", "diff"):
            sub.add_argument("--offset", type=int, default=0)
        if action == "apply":
            sub.add_argument("patch", type=Path, help="Trusted operator-selected edit JSON")
        if action == "test":
            sub.add_argument("--suite", required=True, choices=list(SUITES))
            sub.add_argument("--timeout", type=int, default=90)
        if action == "result":
            sub.add_argument("execution", type=UUID)
        if action == "cleanup":
            sub.add_argument(
                "--purge-results",
                action="store_true",
                help="Delete retained evidence for this workspace",
            )
    args = parser.parse_args()
    try:
        if args.action == "test":
            result = run(args.workspace, args.suite, args.timeout)
            print(result.model_dump_json())
            return 0 if result.status == "PASSED" else 1 if result.status == "FAILED" else 2
        with exclusive():
            if args.action == "result":
                print(record(args.workspace, args.execution).model_dump_json())
            elif args.action == "cleanup":
                print(json.dumps({"examined": recover(args.workspace, prune=args.purge_results)}))
            else:
                ws = (
                    Workspace.create(args.issue)
                    if args.action == "create"
                    else Workspace.load(args.workspace)
                )
                if args.action == "apply":
                    ws.apply(bounded(args.patch, PATCH_LIMIT))
                elif args.action == "discard":
                    if ws.issue_id:
                        raise ValueError("Issue evidence is protected")
                    ws.discard()
                elif args.action in ("read", "diff", "search", "files"):
                    print(
                        json.dumps(
                            ws.inspect(
                                args.action, getattr(args, "term", ""), getattr(args, "offset", 0)
                            )
                        )
                    )
                    return 0
                print(json.dumps(ws.metadata()))
        return 0
    except (ValueError, OSError, ValidationError, Infrastructure) as exc:
        print(json.dumps({"status": "REJECTED", "reason": type(exc).__name__}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
