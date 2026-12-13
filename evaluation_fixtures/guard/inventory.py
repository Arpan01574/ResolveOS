"""Reviewable capability manifest derived from the actual registration objects."""

import json
from pathlib import Path

from resolveos.agent.tools import INTERNAL, PUBLIC, REGISTRY


def inventory():
    rows = []
    for key, t in sorted(REGISTRY.items()):
        assert key == t.name
        profiles = (
            ["staff", "repair", "product"]
            if t.capability in INTERNAL
            else (
                ["member", "staff", "repair", "product"]
                if t.capability in PUBLIC
                else [t.capability]
            )
        )
        rows.append(
            dict(
                tool=key,
                input=t.schema.__module__ + "." + t.schema.__name__,
                output="Observation(data, truncated, trusted)",
                capability=t.capability,
                profiles=profiles,
                scope={
                    "crm": "enrolled synthetic CRM",
                    "diagnostic": "enrolled synthetic CRM staff",
                    "repair": "enrolled run and exact baseline",
                    "engineering": "approved CollectCRM export",
                    "archive": "visible issue or shared organization archive",
                    "product": "current issue revision and mandate",
                    "memory": "private issue history and authorized organization memory",
                }.get(t.capability, "visible issue"),
                operation=t.operation,
                effect=t.effect,
                risk=t.risk,
                approval=t.approval,
                timeout_seconds=t.timeout,
                output_bytes=t.max_bytes,
                evidence="scoped action journal, successful tool results may be cited",
                idempotent=t.idempotent,
                version=t.version,
            )
        )
    return rows


if __name__ == "__main__":
    Path("docs/capabilities.json").write_text(
        json.dumps(inventory(), indent=2, sort_keys=True) + "\n", encoding="utf8"
    )
