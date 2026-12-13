"""Open the local ResolveOS Studio dashboard in Chrome."""

import argparse
import os
import subprocess
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--tour", action="store_true", help="Start with the guided tour")
    mode.add_argument("--role", choices=("admin", "engineer", "requester", "stakeholder", "peer"))
    mode.add_argument("--login", action="store_true", help="Show the empty Studio sign-in page")
    mode.add_argument("--videos", action="store_true", help="Play the three local recordings")
    parser.add_argument("--check", action="store_true", help="Verify the selected view headlessly")
    args = parser.parse_args()
    if args.videos:
        player = ROOT / "docs" / "assets" / "demo" / "index.html"
        for name in (
            "index.html",
            "ResolveOS-demo.mp4",
            "ResolveOS-intake.mp4",
            "ResolveOS-advanced.mp4",
        ):
            if not player.with_name(name).is_file():
                raise SystemExit(f"Missing recording file: {name}")
        if args.check:
            print("Found the local player and all three recordings.")
        elif not webbrowser.open(player.as_uri()):
            raise SystemExit(f"Open {player} in your browser.")
        return 0

    python = ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.is_file():
        raise SystemExit("Set up the project environment first. See docs/guides/INSTALLATION.md.")

    # Use the checkout's interpreter and Studio even when launched from another folder.
    command = [str(python), "-E", "-B", "-u", "-X", "utf8", "-m", "evaluation_fixtures.ui.showcase"]
    if not args.tour:
        command.append("--workspace")
    if args.role:
        command.extend(["--role", args.role])
    if args.login:
        command.append("--login")
    if args.check:
        command.append("--check")
    action = "Checking" if args.check else "Opening"
    view = "guided tour" if args.tour else "sign-in page" if args.login else "dashboard"
    print(f"{action} the local ResolveOS {view}...", flush=True)
    try:
        return subprocess.run(command, cwd=ROOT, check=False).returncode
    except KeyboardInterrupt:
        return 130
    except OSError as exc:
        raise SystemExit(
            f"Cannot start the project Python at {python}. Check the setup guide."
        ) from exc


if __name__ == "__main__":
    raise SystemExit(main())
