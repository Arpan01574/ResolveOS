"""Conservative comparisons for scoped human clarifications. Keep raw answers authoritative."""

import re
import unicodedata
from collections.abc import Iterable
from typing import Any

from resolveos.memory.store import Unit
from resolveos.persistence.models import Message

from .models import Interrupt

_MONTH = re.compile(
    r"\b(?:january|february|march|april|may|june|july|august|september|october|november|december|\d{4}-\d{2}(?:-\d{2})?)\b",
    re.I,
)
_UNCERTAIN = re.compile(
    r"\b(?:not|no|unsure|except|maybe|possibly|unknown|uncertain|partial|instead|don.t know|but|or|correction|actually|outdated|formerly|previously)\b|\?",
    re.I,
)


def normal(s: str) -> str:
    return " ".join(re.findall(r"\w+", s.casefold()))


def terms(text: str) -> tuple[str, ...]:
    clean = re.sub(
        r"\b(?:(?:reporting )?(?:period|month|window)|date range|time frame|timeframe|dates|date interval)\b",
        "period",
        normal(text),
    )
    framing = set(
        "a an the please can could would you tell me specify provide clarify which what is are like want to do specific".split()
    )
    if "period" in clean.split():
        framing.update("should we compare affected use looking at for check reporting".split())
    return tuple(w for w in clean.split() if w not in framing)


def repeats(first: str, second: str) -> bool:
    left = terms(first)
    return normal(first) == normal(second) or (bool(left) and left == terms(second))


def question_intent(question: str) -> str:
    """Normalize equivalent requests for display only, retaining scope and alternatives."""
    text = unicodedata.normalize("NFKC", question).strip().casefold().removesuffix("?")
    text = re.sub(r"[‐‑–]", "-", text)
    # Examples may carry real scope. Do not discard dates, counts, alternatives or exceptions.
    if not text or re.search(r"[?;!\n]|\b(?:except|unless|instead|excluding|not|without)\b", text):
        return ""
    text = " ".join(text.removesuffix(".").split())
    text = re.sub(
        r"^(?:(?:could|can|would) you (?:please )?|please )"
        r"(?:tell me|provide|specify|confirm|give|clarify) (?:whether )?",
        "",
        text,
    )
    text = re.sub(r"^(?:what|which) (?:is |are )?", "", text)
    text = re.sub(r"^(?:the )?(?:specific |exact )?", "", text)
    # Preserve the actor and tense. Never swap the two sides of a comparison.
    text = re.sub(r"\bdid (.+?) use\b", r"\1 used", text)
    text = re.sub(r"\b(?:that |which )?(?:was|were) used by (.+)$", r"\1 used", text)
    text = re.sub(r"\b(?:for|during) the calculation$", "for calculation", text)
    text = re.sub(
        r"\b(?:you want to use|should (?:we use|be (?:used|applied))) for (?:(?:the )?calculation)$",
        "for calculation",
        text,
    )
    text = re.sub(r"\b(?:time frame|date range|reporting window)\b", "reporting period", text)
    text = re.sub(r"^does (?:the )?([\w -]+?) count\b", r"\1 counts", text)
    text = re.sub(r"\bor does it (?:also )?include\b", "or include", text)
    text = re.sub(r"\bor if ([\w -]+) (?:is|are) included$", r"or include \1", text)
    # Only remove a repeated population when the same count already names it.
    text = re.sub(r"(\bcounts an? ([a-z]+) as [^,]+, or include )\2s with ", r"\1", text)
    return " ".join(text.rstrip(".").split())


def answered_paraphrase(first: str, proposed: str, answer: str) -> bool:
    """Only the question is redundant. The reply is never evidence of an unknown fact."""
    intent = question_intent(first)
    if len(intent.split()) < 2 or intent != question_intent(proposed) or "?" in answer:
        return False
    if answered_or_unavailable(first, answer, []):
        return True
    # A confirmed reporting period does not answer which dates two people
    # actually used. Require an explicit "both" and the exact ordered actors.
    assertion, *rest = " ".join(answer.casefold().split()).rstrip(".").split(". ")
    unknown = re.fullmatch(
        r"(?:the )?(?:actual )?dates used by ([a-z -]+ and [a-z -]+) are both unknown", assertion
    )
    return bool(
        unknown
        and unknown[1].count(" and ") == 1
        and intent.startswith(f"dates {unknown[1]} used for ")
        and not re.search(r"\b(?:and|or|also)\b", intent.split(" used for ", 1)[1])
        and all(
            re.fullmatch(
                r"(?:the )?(?:(?:requested )?(?:reporting period|scope|window) remains [\w ,–-]+"
                r"|[a-z -]+ remains (?:unresolved|unknown|unconfirmed))",
                line,
            )
            for line in rest
        )
    )


def supplied_count(question: str, objective: str, messages: Iterable[str] = ()) -> bool:
    """Recognize a request for an explicitly reported count in a two-source comparison.

    This only prevents asking the reporter to repeat a number. Neither number
    is a verified observation or a substitute for a registered read.
    """
    if _UNCERTAIN.search(objective) or _UNCERTAIN.search(question.rstrip("?")):
        return False
    reported = re.fullmatch(
        r"the (?P<period>[a-z]+ \d{4}) [a-z ]+ for (?P<scope>[a-z ]+) "
        r"(?:shows|lists|reports) \d+ (?P<metric>[a-z ]+?)(?: so far)?\. "
        r"the (?P<source>[a-z]+ [a-z ]+) (?:has|shows|lists|reports) \d+\.?",
        objective.strip(),
        re.I,
    )
    if not reported or not _MONTH.search(reported["period"]):
        return False
    for body in messages:
        if body == objective:
            continue
        # A policy's effective date is not a correction to a reported count.
        remainder = re.sub(r"\b\d{1,2}\s+" + _MONTH.pattern, "", body, flags=re.I)
        if re.search(
            r"\d|\b(?:corrected|correction|actually|revised|wrong|updated)\b", remainder, re.I
        ):
            return False
    metric = re.escape(reported["metric"])
    label = re.escape(f"{reported['scope']} {reported['source']}")
    period = re.escape(reported["period"])
    return bool(
        re.fullmatch(
            rf"(?:what is the (?:exact )?(?:number|count) of {metric}|how many {metric} (?:are|were))"
            rf" (?:recorded|reported|listed) in the {label} for {period}\?",
            question.strip(),
            re.I,
        )
    )


def _storage_subject(question: str) -> str:
    """Ignore example storage media, while preserving the subject and requested scope."""
    if re.search(r"\b(?:except|not|only|instead|before|after)\b", question, re.I):
        return ""
    text = re.sub(r"\((?:e\.g\.,? )?(?:specific )?[^()]*\bor\b[^()]*\)", "", question.casefold())
    text = re.sub(r"\b(?:the )?system['’]s |['’]s\b", "", text)
    match = re.fullmatch(
        r"(?:could you indicate|please specify(?: the exact location)?) where (?:the )?"
        r"([a-z ]+ (?:configuration|settings?)) (?:is|are) stored"
        r"(?: so (?:we|i) can search for [a-z ]+)?",
        normal(text),
    )
    return match[1] if match else ""


def _feature_request(question: str) -> str:
    """Compare proposed features separately from questions about existing capabilities."""
    text = re.sub(r"\(e\.g\.,? [^()]*\)", "", question, flags=re.I)
    text = normal(text)
    match = re.fullmatch(
        r"(?:could you specify|please describe) (?:the )?([a-z ]+) (?:features|capabilities) "
        r"you (?:envision|have in mind) (?:for reducing|that could streamline) (.+)",
        text,
    )
    if not match or re.search(r"\b(?:not|except|only|instead|currently|already)\b", text):
        return ""
    scope = re.sub(r"\badministrative\b", "admin", match[2])
    scope = re.sub(r"\badmin (?:tasks|work)\b", "admin", scope)
    return match[1] + " / " + scope.replace(" for the ", " for ")


def _request_shape(question: str) -> str:
    """Keep ordered scope, dates, qualifiers and negation when comparing unavailable facts."""
    text = normal(re.sub(r"\bdates\s*\(day numbers\)", "dates", question, flags=re.I))
    text = re.sub(r"^(?:(?:could|can) you |please )(?:provide|give|specify) ", "", text)
    text = re.sub(r"\bthat (?:was|were) used\b", "used", text)
    text = re.sub(r"\bnumber of ([a-z]{4,})(?<!s)s\b", r"\1 count", text)
    text = re.sub(r"\bcorresponding number\b", "corresponding count", text)
    text = re.sub(r"\brecorded in\b", "from", text)
    if _MONTH.search(text):
        text = text.removesuffix(" for the same period")
    return " ".join(word for word in text.split() if word != "the")


def unavailable_repeat(first: str, proposed: str, answer: str) -> bool:
    """A display guard only. Never substitute a fact or certify a recovery receipt."""
    if "?" in answer:
        return False
    if (
        re.search(
            r"\b(?:features?|feature requirements)\b[^.!?]*\b(?:are|remain) (?:still )?undecided\b",
            answer,
            re.I,
        )
        and (intent := _feature_request(first))
        and intent == _feature_request(proposed)
    ):
        return True
    if "unknown" not in answer.casefold():
        return False
    if (
        answered_or_unavailable(first, answer, [])
        and (subject := _storage_subject(first))
        and subject == _storage_subject(proposed)
    ):
        return True
    request = _request_shape(first)
    if not request or request != _request_shape(proposed):
        return False
    # A pair of adjacent months can describe one period.
    scope = re.sub(rf"{_MONTH.pattern} and {_MONTH.pattern}", "period", request)
    if re.search(r"\b(?:or|not|if|except|unless|instead|only|also)\b", scope):
        return False
    lines = [line.strip() for line in answer.splitlines() if line.strip()]
    if len(lines) > 1:
        labels = {
            normal(m[1])
            for line in lines
            if (m := re.fullmatch(r"([^:]+):\s*unknown[.]?", line, re.I))
        }
        if len(labels) != len(lines) or len(labels) != scope.split().count("and") + 1:
            return False
        for part in scope.split(" and "):
            matched = {name for name in labels if name and f" {name} " in f" {part} "}
            if len(matched) != 1:
                return False
            labels -= matched
        return not labels
    # An answer can state the reporting scope first, then name the unavailable field.
    final = re.split(r"[.!]\s+", answer.strip())[-1]
    match = re.fullmatch(r"(?:the )?([\w -]+) (?:is|are) unknown[.]?", final, re.I)
    if not match:
        return False
    subject = _request_shape(match[1]).replace(" used by ", " used for ")
    return (
        len(subject.split()) >= 2
        and "and" not in scope.split()
        and f" {subject} " in f" {request} "
    )


def answered_or_unavailable(question: str, answer: str, later: list[str]) -> bool:
    """Only for a complete, linked ANSWER to an equivalent question.

    An explicit lack of knowledge closes this request to the respondent. It
    never supplies a fact. Allow clarification again after new context.
    """
    if (
        not later
        and "?" not in answer
        and re.match(
            r"^unknown(?:[.!]?(?:\s*$)|\s+(?:whether|which|when|if)\b|[.!]\s+no\b)",
            answer.strip(),
            re.I,
        )
    ):
        return True
    return settled(question, answer, later)


def settled(question: str, answer: str, later: Iterable[str]) -> bool:
    # A single explicitly identified trace remains supplied when the respondent
    # rules out additional identifiers. Don't infer this for multi-part questions.
    if (
        re.search(r"\b(?:request|trace|log|correlation)\s+(?:ids?|identifiers?)\b", question, re.I)
        and not re.search(r"\b(?:and|also|when|why|how)\b", question, re.I)
        and len(re.findall(r"\b[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}\b", answer, re.I)) == 1
        and re.search(
            r"\b(?:request|trace|correlation|log)\s+id\s*(?:is|:|=)?\s*[\da-f]{8}-", answer, re.I
        )
    ):
        answer = re.sub(
            r"\bno (?:further|other|additional) (?:log |trace |request )?(?:ids?|identifiers?)\b",
            "",
            answer,
            flags=re.I,
        )
        answer = re.sub(r"\bno actual (?:calls|requests|transactions)\b", "", answer, flags=re.I)
    if not answer.strip() or _UNCERTAIN.search(answer):
        return False
    periods = set(_MONTH.findall(answer.casefold()))
    for message in later:
        if _UNCERTAIN.search(message) or (set(_MONTH.findall(message.casefold())) - periods):
            return False
    if terms(question) == ("period",):
        return bool(
            periods
            or re.search(r"\b(?:week|quarter|day|yesterday|today|year|q[1-4])\b", answer, re.I)
        )
    return True


def supplied_period(question: str, body: str) -> bool:
    return (
        terms(question) == ("period",)
        and len(_MONTH.findall(body)) == 1
        and bool(
            re.search(r"\b(?:for|during|in|only|period)\s+(?:the\s+)?" + _MONTH.pattern, body, re.I)
        )
        and not _UNCERTAIN.search(body)
    )


async def linked_answers(u: Unit, items: list[Interrupt]) -> dict[str, dict[str, Any]]:
    ids = {i.reply_id for i in items if i.reply_id and i.status in {"ANSWER", "PARTIAL"}}
    if not ids:
        return {}
    rows = await u.db.scalars(u.scoped(Message).where(Message.id.in_(ids)))
    return {
        str(m.id): {
            "response": m.content[:900],
            "actor": str(m.actor_user_id),
            "truncated": len(m.content) > 900,
            "sequence": m.sequence_number,
        }
        for m in rows
    }
