"""Two independent evidence decisions, with a single screened synthetic input and no app writes."""

import asyncio
from uuid import UUID, uuid4, uuid5

from resolveos.agent.contracts import Decision, Finish
from resolveos.agent.dispatch import Session, encode
from resolveos.agent.gateway import Config
from resolveos.agent.quota import Blocked, Ledger
from resolveos.agent.routing import PRIMARY, Resolution, Task
from resolveos.agent.screening import Screen, verify
from resolveos.core.errors import Failure

# Protect the full engineering floor in addition to the verification and recovery envelope.
INTAKE = {Task.SCREEN: 1, Task.VERIFY: 3}
RECOVERY = {Task.SCREEN: 19, Task.SAFETY: 3, Task.REASON: 4, Task.SELECT: 2, Task.VERIFY: 2}


async def check(config: Config, org: UUID) -> dict[str, object]:
    key = config.require_groq(org)
    opts = config.options
    if (
        not opts.protect_repair
        or not opts.campaign
        or opts.campaign_calls > 80
        or opts.campaign_tokens > 250000
    ):
        raise Blocked("campaign_required")
    ledger = Ledger(opts)
    ledger.review_preflight(RECOVERY)
    ident = uuid5(org, opts.campaign + "/independent-evidence-check")
    with ledger.snapshot() as db:
        if db.execute("SELECT 1 FROM calls WHERE resolution=?", (str(ident),)).fetchone():
            raise Blocked("already_checked")
    # Both reviewer inputs contain the same small, fully synthetic observation.
    # Keep expected outcomes outside the messages. Neither review sees the other claim.
    obs = {"tool": "inventory", "arguments": "{}", "data": {"depot": "East", "units": 12}}
    claims = ["East depot holds 12 units.", "East depot holds 19 units."]
    session = Session(
        key, opts, Resolution(id=ident, calls=3, retries=1), uuid4(), organization=org
    )
    await Screen(org).inspect(session, "synthetic_review", encode([obs, *claims]))
    source = uuid4()
    results = []
    for claim in claims:
        proposed = Decision(
            summary=claim,
            evidence=[source],
            action=Finish(
                kind="RESPOND", destination="requester", next_step="Report the quantity."
            ),
        )
        session.correlation = uuid4()
        try:
            await verify(session, PRIMARY, proposed, {str(source): obs})
        except Failure as exc:
            if exc.code != "verification_disagreement":
                raise
            results.append("disagreement")
        else:
            results.append("supported")
    if results != ["supported", "disagreement"]:
        raise Failure(422, "review_calibration_failed")
    return {"outcomes": results, "requests": len(session.events), "resolution": str(ident)}


if __name__ == "__main__":
    import argparse
    from pathlib import Path

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", required=True)
    parser.add_argument("--campaign", required=True)
    args = parser.parse_args()
    cfg = Config()
    ledger_path = Path(__file__).resolve().parents[2] / ".resolve_cache/groq.sqlite3"
    if (
        not cfg.organization
        or cfg.options.ledger != ledger_path.resolve(strict=True)
        or cfg.options.campaign != args.campaign
    ):
        raise SystemExit("scope_required")
    try:
        print(encode(asyncio.run(check(cfg, cfg.organization))))
    except (Blocked, Failure) as error:
        raise SystemExit(error.code) from None
