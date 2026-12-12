"""Deterministic contract inputs only. Never available to the deployed provider factory."""

import json

from resolveos.agent.gateway import Capabilities, Config, Reply
from resolveos.agent.runtime import Runtime


class Script:
    capabilities = Capabilities(usage=False)

    def __init__(self, *items):
        self.items = list(items)
        self.requests = []

    async def generate(self, request):
        self.requests.append(request)
        data = json.loads(request.inputs)
        item = self.items.pop(0)
        if callable(item):
            item = item(data)
        if isinstance(item, Reply):
            return item
        if isinstance(item, str):
            return Reply(text=item)
        return Reply(text=json.dumps(item))


def runtime(store, url, *items, provider=None):
    return Runtime(
        store,
        url,
        Config(
            _env_file=None,
            provider="disabled",
            model="fixture",
            crm_organization=store.organization_id,
        ),
        provider=provider or Script(*items),
    )


def decision(kind, refs=(), summary="Contract decision", **fields):
    return dict(action=dict(kind=kind, **fields), evidence=list(refs), summary=summary)


def call(name, **args):
    return decision(
        "CALL_TOOL", tool=name, arguments=json.dumps(args), expected="Scoped observation"
    )


def ask(key="timeframe", question="Which reporting period is affected?"):
    return decision(
        "ASK_USER",
        question=question,
        key=key,
        ambiguity="timeframe",
        why_needed="Select the applicable records",
        human_only=True,
    )


def evidence(data):
    return [
        a["id"]
        for a in data["untrusted"]["recent"]
        if a["status"] == "SUCCEEDED" and a["decision"]["action"]["kind"] == "CALL_TOOL"
    ]


def finish(data):
    return decision(
        "HANDOFF",
        evidence(data),
        destination="engineering",
        next_step="Review the collected evidence",
    )


def escalate():
    return decision("ESCALATE", destination="operator", next_step="Review blocker")


def classify(label, certainty="PROVISIONAL", disposition="INVESTIGATE"):
    return lambda data: decision(
        "CLASSIFY",
        evidence(data),
        label=label,
        certainty=certainty,
        disposition=disposition,
        contradicts=[],
        alternative="UNKNOWN",
        missing="",
    )
