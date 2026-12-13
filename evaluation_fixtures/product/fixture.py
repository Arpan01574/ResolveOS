"""Synthetic decisions supplied to the existing Script provider. No production templates."""

from dataclasses import dataclass
from uuid import UUID

from evaluation_fixtures.agent.fixture import call, runtime
from resolveos.agent.contracts import Limits
from resolveos.memory.store import Store
from resolveos.product.contracts import Assignment
from resolveos.product.revisions import appoint
from resolveos.product.views import View, inspect

AI = "We need AI to improve agent productivity."
ANSWER = "Reduce manual report preparation for agents. Reuse existing fields. Do not change who can see them."
DOWNLOAD = "Provide agent downloads of customer reports."
ALL = "Agents need access to download reports for all customers."
ASSIGNED = "Agents must only download reports for their assigned customers."


def position(source, value="assigned_only", population="agent"):
    return dict(
        message=source,
        requirement="report",
        feature="reports",
        population=population,
        operation="download",
        condition="normal",
        attribute="access",
        value=value,
    )


def requirement(source, download=False):
    return dict(
        statement="Allow assigned-only report downloads"
        if download
        else "Prefill report fields from existing records",
        sources=[source],
        kind="functional",
        priority="must",
        rationale="Avoid manual re-entry",
        objective="speed",
        users="agents",
        access="assigned_only",
        edge_cases=["Reject stale assignments and empty selections"],
        criteria={
            "visible": dict(
                given="A signed-in agent has assigned records",
                when="They request a report",
                then="The report contains only assigned records"
                if download
                else "Assigned fields are prefilled without retyping",
                verification="Compare returned fields with a seeded account and deny other accounts",
            )
        },
    )


def sections(message, proof, *, download=False, observed=None):
    metric = dict(
        objective="speed",
        unit="seconds",
        population="all agents",
        window="2026-01-01/2026-03-01",
        method="Compare summed report preparation seconds across equal periods with matched workload and case mix",
        baseline="unknown",
        measurement_plan="No per-report timer yet. Instrument preparation and record four weeks before rollout.",
    )
    if observed:
        ref, value = observed
        metric.update(
            baseline="observed",
            value=value,
            source=ref,
            field="activity_seconds.report_preparation",
            target=round(value * 0.95, 2),
            basis="Proposed five percent reduction for a matched workload pilot. Recorded effort may overlap.",
        )

    def option(name, automation):
        return dict(
            statement=name,
            sources=[proof, message],
            automation=automation,
            benefit="Avoid repetitive transcription",
            limitation="Needs validation against the source",
            effort="medium",
            tradeoff="Review generated output"
            if automation == "ai"
            else "Only structured fields can be reused",
        )

    return dict(
        discovery=dict(
            summary="Reduce manual reporting work",
            problem=dict(statement="Agents prepare assigned reports manually", sources=[message]),
            workflow="Agents copy fields from existing records",
            users=["agents"],
            stakeholders=[
                dict(group="operations", message=message, interest="Report preparation time")
            ],
            capabilities=dict(statement="Check available CRM report support", sources=[proof]),
            objectives=dict(
                speed=dict(statement="Reduce recorded reporting effort", sources=[message])
            ),
            non_goals=["Changing customer assignments"],
        ),
        solution=dict(
            options={
                "reuse": option(
                    "Download assigned reports" if download else "Reuse structured data", "non_ai"
                ),
                "generate": option("Generate an AI draft", "ai"),
            },
            selected="reuse",
            rationale="Structured data can be reused without generated content",
            confidence="medium",
            feasibility=dict(
                statement="Check integration with the existing reporting surface before rollout",
                sources=[proof],
            ),
            constraints=["Keep the current assignment boundary"],
            security="Recheck assignment at time of use",
            risks={"Stale assignments": "Reject outdated grants at read time"},
        ),
        metrics={"effort": metric},
        requirements={"report": requirement(message, download)},
    )


def plan(state, cycle=False):
    return dict(
        number=state["number"],
        digest=state["digest"],
        tickets={
            "build": dict(
                title="Assigned report service",
                category="backend",
                scope="Return assigned report fields only",
                priority="must",
                coverage={"report": ["visible"]},
                verification="Check positive and denied reads",
                depends=["check"] if cycle else [],
            ),
            "check": dict(
                title="Test report isolation",
                category="testing",
                scope="Verify access with two distinct agents",
                priority="must",
                coverage={"report": ["visible"]},
                depends=["build"],
                verification="No other agent records returned",
            ),
        },
    )


def target(state):
    return dict(number=state["number"], digest=state["digest"])


def review(data):
    assert "digest" in data["untrusted"]["product"], [
        e["observation"] for e in data["untrusted"]["recent"][-2:]
    ]
    return call("product_review", **target(data["untrusted"]["product"]))


def propose(data):
    return call("ticket_plan", **plan(data["untrusted"]["product"]))


@dataclass
class Case:
    ctx: object
    db: str
    issue: UUID
    run: UUID
    agent: object

    def store(self, role="engineer"):
        return Store(self.ctx.db, self.ctx.org.id, self.ctx.users[role].id, self.issue)

    def worker(self, *items):
        return runtime(self.store(), self.db, *items)

    @property
    def path(self):
        return f"{self.ctx.path}/{self.issue}"

    async def message(self, role, body):
        res = await self.ctx.client.post(
            self.path + "/messages", headers=self.ctx.auth(role), json=dict(content=body)
        )
        assert res.status_code == 201, res.text
        return res.json()["id"]

    async def view(self, view="status", role="engineer", **extra):
        return await inspect(self.store(role), View(view=view, **extra))

    async def decide(
        self,
        choice="APPROVE",
        role="admin",
        reason="Synthetic reviewer confirms the scoped pilot",
        pending=None,
    ):
        if pending is None:
            pending = (await self.agent.inspect(self.run))["pending"]
        return await self.ctx.client.post(
            f"{self.path}/agent/runs/{self.run}/interrupts/{pending['id']}/respond",
            headers=self.ctx.auth(role),
            json=dict(choice=choice, binding=pending["binding"], response=reason),
        )


async def start(ctx, database, title=AI, reviewer="admin"):
    result = await ctx.client.post(ctx.path, headers=ctx.auth(), json=dict(problem_statement=title))
    assert result.status_code == 201, result.text
    issue = UUID(result.json()["id"])
    rt = runtime(Store(ctx.db, ctx.org.id, ctx.users["engineer"].id, issue), database)
    rid = await rt.start(product=True, limits=Limits(tools=19, calls=23, seconds=300))
    case = Case(ctx, database, issue, rid, rt)
    await appoint(case.store("admin"), Assignment(reviewer=ctx.users[reviewer].id))
    return case


async def drive(c, *items):
    agent = c.worker(*items)
    result = await agent.resume(c.run)
    events = await agent.events(c.run)
    if result["status"] in {"ESCALATED", "FAILED", "BUDGET_EXHAUSTED"}:
        raise AssertionError(
            (
                result["conclusion"],
                [
                    (e["detail"].get("name"), e["detail"].get("reason"))
                    for e in events
                    if e["kind"] == "ACTION_RESULT"
                ],
            )
        )
    return result


async def ready(c, **extra):
    feedback = await c.message("stake", ANSWER)

    def edit(data):
        proof = data["untrusted"]["recent"][-1]["id"]
        return call(
            "product_edit",
            expected=0,
            reason="Initial pilot",
            sections=sections(feedback, proof),
            **extra,
        )

    result = await drive(c, call("repo_metadata"), edit, review)
    assert result["status"] == "WAITING_FOR_REVIEW", result
    return result["pending"]
