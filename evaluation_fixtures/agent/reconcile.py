"""One reviewed historical Groq export. No network, requests, resets or key-based pools."""

import argparse
import csv
import hashlib
import io
import sqlite3
from pathlib import Path
from time import time

from resolveos.agent.quota import Ledger
from resolveos.agent.routing import GUARD, PRIMARY, ROUTINE, Options

# Original trusted export reviewed against the 13 December handoffs. Reject
# replacement CSVs, including hand-edited files or partial exports.
EXPORT_SHA256 = "ff032e394ccb95bd48c5ff7d9d41ea72e62c6f0d390debed8989339c61f7b28b"
# First delivery predates the per-request ledger. Source counts, known successful
# token totals and interrupted holds are pinned to docs/evaluation/AGENT_EVALUATION.md
# and docs/intelligence/MULTI_MODEL.md. The interrupted call had a hard 32k context ceiling.
BATCHES = {
    PRIMARY: (30, 26, 85203, 32000),
    ROUTINE: (17, 6, 20678, 0),
    GUARD: (4, 4, 165, 0),
}


def check(ok):
    if not ok:
        raise ValueError("Historical accounting evidence did not match. No changes applied.")


def plan(db: sqlite3.Connection, records):
    check(len(records) == 159 and len({r["request_id"] for r in records}) == 159)
    check(len({r["project_id"] for r in records}) == 1)
    for r in records:
        check(
            r["status_code"] in ("200", "400")
            and int(r["input_tokens"]) > 0
            and int(r["output_tokens"]) >= 0
        )
        check(
            int(r["input_tokens"])
            == int(r["input_cached_tokens"]) + int(r["input_non_cached_tokens"])
        )
    ordered = sorted(records, key=lambda row: int(row["created_at"]))
    calls = db.execute(
        "SELECT * FROM calls WHERE campaign IN ('multi_20261213','phase55_1213') ORDER BY created"
    ).fetchall()
    check(len(calls) == 108)
    check(int(ordered[50]["created_at"]) / 1000 < calls[0]["created"] - 30)
    entries = []
    for model, (count, ok, known, hold) in BATCHES.items():
        prior = db.execute(
            "SELECT * FROM prior WHERE reference=? AND model=?", ("20261213-" + model, model)
        ).fetchone()
        check(prior and prior["requests"] == count + int(bool(hold)))
        old = [r for r in ordered[:51] if r["model"] == model]
        success = [r for r in old if r["status_code"] == "200"]
        check(len(old) == count and len(success) == ok)
        check(sum(int(r["input_tokens"]) + int(r["output_tokens"]) for r in success) == known)
        ins = sum(int(r["input_tokens"]) for r in old)
        outs = sum(int(r["output_tokens"]) for r in old)
        check(known + hold <= prior["tokens"])
        entries.append(
            (
                "prior",
                prior["reference"],
                model,
                prior["expires"],
                prior["requests"],
                prior["tokens"],
                ins,
                outs,
                hold,
            )
        )
    # Confirm the entire later population, including the four otherwise unmetered
    # 400s. Preserve per-model chronology. The client clock led by 0.8 to 4.1 s.
    for model in {c["model"] for c in calls}:
        events = [r for r in ordered[51:] if r["model"] == model]
        matched = [c for c in calls if c["model"] == model]
        check(len(events) == len(matched))
        for c, r in zip(matched, events, strict=True):
            check(
                c["status"] == int(r["status_code"])
                and 0 <= c["created"] - int(r["created_at"]) / 1000 <= 5
            )
            ins, outs = int(r["input_tokens"]), int(r["output_tokens"])
            if c["status"] == 200:
                check((c["inputs"], c["outputs"], c["tokens"]) == (ins, outs, ins + outs))
                continue
            check(
                c["outcome"] == "json_validate_failed"
                and c["inputs"] is None
                and c["outputs"] is None
            )
            check(c["tokens"] == c["reserved_input"] + c["reserved_output"])
            entries.append(("calls", c["id"], model, c["created"], 1, c["tokens"], ins, outs, 0))
    check(len(entries) == 7)
    return entries


def reviewed(db):
    # Captured from the validated export before the original Downloads file moved.
    # Check the source records again, including the totals on all 104 successes.
    legacy = {
        PRIMARY: (165792, 94754, 5015),
        ROUTINE: (173495, 52764, 1615),
        GUARD: (165, 165, 0),
    }
    errors = [
        (1797118068597, 1277, 329, 4),
        (1797124626364, 5497, 2146, 145),
        (1797124753269, 6457, 2687, 9),
        (1797124813369, 6144, 2800, 68),
    ]
    entries = []
    for model, (charge, ins, outs) in legacy.items():
        count, _, _, hold = BATCHES[model]
        row = db.execute(
            "SELECT * FROM prior WHERE reference=? AND model=?", ("20261213-" + model, model)
        ).fetchone()
        check(row and row["tokens"] == charge and row["requests"] == count + int(bool(hold)))
        entries.append(
            (
                "prior",
                row["reference"],
                model,
                row["expires"],
                row["requests"],
                charge,
                ins,
                outs,
                hold,
            )
        )
    rows = db.execute(
        "SELECT * FROM calls WHERE campaign IN ('multi_20261213','phase55_1213') ORDER BY created"
    ).fetchall()
    ok = [r for r in rows if r["status"] == 200]
    check(len(rows) == 108 and len(ok) == 104 and sum(r["tokens"] for r in ok) == 39109)
    for row, (stamp, charge, ins, outs) in zip(
        [r for r in rows if r["status"] != 200], errors, strict=True
    ):
        check(
            row["model"] == "qwen/qwen3.8-27b"
            and row["status"] == 400
            and row["outcome"] == "json_validate_failed"
        )
        check(row["tokens"] == charge and 0 <= row["created"] - stamp / 1000 <= 5)
        check(row["inputs"] is None and row["outputs"] is None)
        entries.append(("calls", row["id"], row["model"], row["created"], 1, charge, ins, outs, 0))
    check(sum(r["tokens"] for r in ok) + sum(r[6] + r[7] for r in entries) == 201610)
    return entries


def reconcile(ledger: Ledger, raw: bytes | None, apply: bool = False):
    digest = EXPORT_SHA256
    check(ledger.options.ledger.is_file())
    if raw is not None:
        check(hashlib.sha256(raw).hexdigest() == digest)
    with ledger.transaction() as db:
        entries = reviewed(db)
        if raw is not None:
            records = list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))))
            check(set(entries) == set(plan(db, records)))
        if apply:
            db.execute("""CREATE TABLE IF NOT EXISTS metering_audit(
                source TEXT NOT NULL CHECK(source IN ('prior','calls')), ref TEXT NOT NULL,
                model TEXT NOT NULL, stamp REAL NOT NULL, requests INTEGER NOT NULL CHECK(requests>0),
                prior_units INTEGER NOT NULL, input_units INTEGER NOT NULL CHECK(input_units>0),
                output_units INTEGER NOT NULL CHECK(output_units>=0),
                held_units INTEGER NOT NULL CHECK(held_units>=0), export_sha256 TEXT NOT NULL,
                recorded_at REAL NOT NULL, PRIMARY KEY(source,ref))""")
            for item in entries:
                previous = db.execute(
                    "SELECT * FROM metering_audit WHERE source=? AND ref=?", item[:2]
                ).fetchone()
                if previous:
                    check(tuple(previous)[:-1] == (*item, digest))
                else:
                    db.execute(
                        "INSERT INTO metering_audit VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                        (*item, digest, time()),
                    )
        return [(item[0], item[2], item[5], item[6] + item[7], item[8]) for item in entries]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("export", type=Path)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    original = Path(__file__).resolve().parents[2] / ".resolve_cache" / "groq.sqlite3"
    check(original.resolve(strict=True) == Options().ledger.resolve(strict=True))
    for row in reconcile(Ledger(Options(ledger=original)), args.export.read_bytes(), args.apply):
        print(*row)
