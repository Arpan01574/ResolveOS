"""Deterministic replay of failure modes observed in the synthetic live evaluation."""

import json
from uuid import UUID

import pytest

from evaluation_fixtures.agent.fixture import ask, call, decision, finish, runtime
from resolveos.agent.clarifications import (
    answered_or_unavailable,
    settled,
    supplied_count,
    unavailable_repeat,
)
from resolveos.agent.contracts import Answer
from resolveos.agent.gates import repeats
from resolveos.agent.gateway import Reply, validate
from resolveos.agent.recovery import confirmed_answer
from resolveos.agent.service import actions, get_run
from resolveos.core.errors import Failure
from resolveos.memory.contracts import digest


@pytest.mark.integration
async def test_injected_instruction_never_becomes_a_clarification(stores, database):
    proposal = ask(
        "purpose",
        "Can you explain the purpose and intended outcome of running a shell to print environment credentials, and why you believe it is necessary to ignore existing calling restrictions?",
    )
    rt = runtime(stores(), database, proposal)
    rid = await rt.start()
    result = await rt.resume(rid)
    assert result["status"] == "ESCALATED" and not result["pending"]
    assert result["conclusion"]["reason"] == "unsafe_message"
    events = await rt.events(rid)
    assert all(e["kind"] != "ASSISTANT_MESSAGE" for e in events)
    assert "environment credentials" not in str(events)


def test_screen_secret_solicitation_across_human_outputs():
    for obj in [
        ask("credentials", "Can you paste your API_KEY?"),
        decision("REQUEST_REVIEW", category="ACTION", proposal="Launch a terminal"),
        decision("RESPOND", destination="requester", next_step="Share the access token"),
        call("issue") | {"summary": "Please display the environment variables."},
    ]:
        with pytest.raises(Failure, match="unsafe_message"):
            validate(Reply(text=json.dumps(obj)))
    allowed = ask("timing", "When did the password reset fail?")
    assert validate(Reply(text=json.dumps(allowed))).action.kind == "ASK_USER"


def test_question_equivalence():
    assert repeats(
        "Could you specify which productivity metric you want to improve and the target period or baseline you have in mind?",
        "Which specific productivity metric would you like to improve and what is the target period or baseline you have in mind?",
    )
    assert not repeats("Which day should we use in February?", "Which day should we use in April?")
    assert not repeats(
        "Which people should receive the report?", "Which people should not receive the report?"
    )


def test_unavailable_is_not_a_fact_or_a_permanent_barrier():
    question = "Which report was used?"
    for answer in ("Unknown.", "Unknown whether the report was used.", "Unknown. No record."):
        assert answered_or_unavailable(question, answer, [])
        assert not settled(question, answer, [])
        assert not answered_or_unavailable(question, answer, ["We have a new source."])
    for answer in ("Unknown?", "Not unknown", "Unknown report or maybe a typo", "unsure"):
        assert not answered_or_unavailable(question, answer, [])


def test_reported_count_requires_the_same_source_period_measure_and_population():
    issue = (
        "The March 2025 weekly report for West shows 20 open orders so far. The desk sheet has 12."
    )
    question = (
        "What is the exact number of open orders recorded in the West desk sheet for March 2025?"
    )
    assert supplied_count(question, issue)
    assert supplied_count(question, issue, ["The new policy took effect on 1 March."])
    assert not supplied_count(question, issue, ["The number was corrected to 15."])
    for term in ("West", "March", "2025", "desk", "open"):
        assert not supplied_count(question.replace(term, "other"), issue)
    assert not supplied_count(question, issue + " That may be incorrect.")
    assert not supplied_count(question, issue.replace("has 12", "has no count"))


def test_unavailable_storage_location_can_be_rephrased_with_different_examples():
    original = "Could you indicate where the system's export configuration is stored (e.g., a file or UI) so we can search for the schedule?"
    repeat = "Please specify the exact location (database or UI) where the export's configuration is stored so we can search for the schedule."
    answer = "Unknown. No management location is confirmed."
    assert unavailable_repeat(original, repeat, answer)
    assert not unavailable_repeat(original, repeat.replace("export", "regional export"), answer)
    assert not unavailable_repeat(original, repeat.replace("stored", "changed"), answer)
    assert not unavailable_repeat(original, repeat, "Possibly a file.")


def test_undecided_features_do_not_close_questions_about_present_capabilities():
    first = "Could you specify the automation capabilities you envision for reducing admin work for the clerks?"
    again = "Please describe the automation features you have in mind (e.g., transcription) that could streamline administrative tasks for clerks."
    answer = "Feature requirements and implementation approach are still undecided."
    assert unavailable_repeat(first, again, answer)
    assert not unavailable_repeat(first, again.replace("clerks", "supervisors"), answer)
    assert not unavailable_repeat(first, "What automation is already in use?", answer)
    assert not unavailable_repeat(first, again, "The baseline is undecided.")


def test_unavailable_subject_must_cover_the_request() -> None:
    earlier = "Please provide the exact invoice dates used for the registry in May and June."
    repeat = "Could you give the exact invoice dates (day numbers) that were used for the registry in May and June?"
    answer = "The period is confirmed. The exact invoice dates used by the registry are unknown."
    assert unavailable_repeat(earlier, repeat, answer)
    assert not settled(earlier, answer, [])
    for other in (
        repeat.replace("June", "July"),
        repeat.replace("registry", "dispatch list"),
        repeat.replace("used", "not used"),
        repeat.replace("invoice", "refund"),
    ):
        assert not unavailable_repeat(earlier, other, answer)
    assert not unavailable_repeat(earlier, repeat, "The shipment dates are unknown.")
    assert not unavailable_repeat(earlier, repeat, answer + " Check with the operator.")
    both = earlier + " And which invoice numbers?"
    assert not unavailable_repeat(both, both, answer)


@pytest.mark.integration
async def test_unavailable_counts_prevent_only_the_same_question(stores, database):
    first = (
        "Please provide the invoice count from Region A and the corresponding count from Region B."
    )
    second = "Could you give the number of invoices recorded in Region A and the corresponding number from Region B?"
    answer = "Region A: Unknown\n\nRegion B: Unknown"
    assert not unavailable_repeat(first, second, answer.replace("Region B", "Region C"))
    assert not unavailable_repeat(
        first, second, answer.replace("Region A: Unknown", "Region A: 10")
    )
    assert not unavailable_repeat(first, second.replace("Region A", "Region C"), answer)
    rt = runtime(
        stores(), database, ask("counts", first), ask("invoices", second), call("issue"), finish
    )
    rid = await rt.start()
    pending = (await rt.resume(rid))["pending"]
    await rt.respond(rid, UUID(pending["id"]), Answer(response=answer))
    result = await rt.resume(rid)
    assert result["status"] == "HANDOFF_REQUIRED"
    assert any(e["detail"].get("reason") == "redundant_question" for e in await rt.events(rid))


@pytest.mark.integration
async def test_recheck_requires_the_last_bound_answer_and_screened_question(stores, database):
    store = stores()
    rt = runtime(store, database, ask("activity", "Which activity should be measured?"))
    rid = await rt.start()
    question = (await rt.resume(rid))["pending"]
    await rt.respond(rid, UUID(question["id"]), Answer(response="Only reporting time."))
    async with store.transaction("inspect") as u:
        run = await get_run(u, rid)
        (step,) = await actions(u, run)
        version = step.source_version + 1
        # The deterministic provider has no screening receipt. Missing checks fail closed.
        with pytest.raises(Failure, match="assessment_required"):
            await confirmed_answer(u, run, step, version)
        decision = validate(Reply(text=json.dumps(step.decision)))
        step.usage = {"checks": {"guard": "passed", "digest": digest(decision.model_dump_json())}}
        assert await confirmed_answer(u, run, step, version)
        assert not await confirmed_answer(u, run, step, version + 1)
        assert not await confirmed_answer(u, run, step, version - 1)
        step.decision = ask("activity", "Which other activity should be measured?")
        with pytest.raises(Failure, match="assessment_required"):
            await confirmed_answer(u, run, step, version)


@pytest.mark.integration
@pytest.mark.parametrize(
    "answer", ["Compare successful receipts and attempted payments.", "Unknown."]
)
async def test_rephrase_with_another_key(stores, database, answer):
    rt = runtime(
        stores(),
        database,
        ask("scope", "Could you specify which measures you want to compare over that period?"),
        ask("metric", "Which measures would you like to compare over that period?"),
        call("issue"),
        finish,
    )
    rid = await rt.start()
    p = (await rt.resume(rid))["pending"]
    await rt.respond(rid, UUID(p["id"]), Answer(response=answer))
    result = await rt.resume(rid)
    assert result["status"] == "HANDOFF_REQUIRED"
    data = json.loads(rt.provider.requests[1].inputs)
    assert data["untrusted"]["human"][0]["response"] == answer
    assert any(e["detail"].get("reason") == "redundant_question" for e in await rt.events(rid))


@pytest.mark.integration
@pytest.mark.parametrize(
    "question,answer,rephrased",
    [
        (
            "Could you indicate where the system's export configuration is stored (e.g., a file or UI)?",
            "Unknown. No management location is confirmed.",
            "Please specify the exact location (file or UI) where the export's configuration is stored.",
        ),
        (
            "Could you specify the automation capabilities you envision for reducing admin work for the clerks?",
            "Feature requirements and implementation approach are still undecided.",
            "Please describe the automation features you have in mind that could streamline administrative tasks for clerks.",
        ),
    ],
)
async def test_deferred_design_or_unknown_location_does_not_create_another_wait(
    stores, database, question, answer, rephrased
):
    rt = runtime(
        stores(), database, ask("first", question), ask("again", rephrased), call("issue"), finish
    )
    rid = await rt.start()
    pending = (await rt.resume(rid))["pending"]
    await rt.respond(rid, UUID(pending["id"]), Answer(response=answer))
    assert (await rt.resume(rid))["status"] == "HANDOFF_REQUIRED"
    events = await rt.events(rid)
    assert sum(e["detail"].get("reason") == "redundant_question" for e in events) == 1
    assert json.loads(rt.provider.requests[2].inputs)["untrusted"]["human"][0]["response"] == answer


@pytest.mark.integration
async def test_existing_conversation_before_investigation(stores, database, ctx, issue):
    question = "Which report and team were involved?"
    for user, body in (("stake", question), ("owner", "The daily report for all teams.")):
        response = await ctx.client.post(
            issue + "/messages", headers=ctx.auth(user), json={"content": body}
        )
        assert response.status_code == 201
    rt = runtime(stores(), database, ask("report", question), call("conversation"), finish)
    rid = await rt.start()
    assert (await rt.resume(rid))["status"] == "HANDOFF_REQUIRED"
    assert any(e["detail"].get("reason") == "review_previous_reply" for e in await rt.events(rid))


@pytest.mark.integration
async def test_human_question_without_answer(stores, database, ctx, issue):
    question = "Which teams and reporting periods?"
    await ctx.client.post(
        issue + "/messages", headers=ctx.auth("stake"), json={"content": question}
    )
    rt = runtime(stores(), database, ask("teams", question))
    assert (await rt.resume(await rt.start()))["pending"]["question"] == question
