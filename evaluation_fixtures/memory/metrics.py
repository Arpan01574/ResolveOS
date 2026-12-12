"""Protected labels. Queries never receive expected text or relevance IDs."""

from math import log2
from statistics import mean
from time import perf_counter

from resolveos.memory.sources import Query

EVENING = "Why can't agents contact customers in the evening?"
# Target source and expected original substrings, including multiple relevant records.
CASES = [
    (EVENING, "chunk", ["19:00"]),
    ("OUTBOUND", "chunk", ["OUTBOUND v1"]),
    ("When may outbound calls start?", "chunk", ["09:00"]),
    ("Which payments count as a collection?", "chunk", ["A collection is a SETTLED"]),
    ("Should refunded payments be excluded?", "chunk", ["REFUNDED"]),
    ("What is the smallest currency unit for amounts?", "chunk", ["paise"]),
    ("How are report dates filtered at midnight?", "chunk", ["local calendar dates"]),
    ("What reporting periods are defaults?", "chunk", ["January and"]),
    ("measuring connected calls", "chunk", ["CONNECTED"]),
    ("What time is spent on data entry?", "chunk", ["manual entry"]),
    ("Which time zone should I use?", "chunk", ["Asia/Kolkata"]),
    ("Which month did the user specify?", "message", ["February"]),
    ("What symptom did the reporter observe?", "message", ["incorrect totals"]),
    ("Which office supplied the spreadsheet?", "message", ["Bengaluru"]),
    ("ERROR_719", "message", ["ERROR_719"]),
    ("Why was the cache explanation rejected?", "record", ["cache"]),
    ("customer export permissions", "record", ["all customers", "assigned customers"]),
    ("diagnostic total", "evidence", ["settled count"]),
    ("docker_cli_missing", "evidence", ["INFRASTRUCTURE_ERROR"]),
    ("Where are receipts stored?", "message", ["receipt vault"]),
]


def metrics(ids, expected, k=3):
    if not expected:
        return None
    positions = [i for i, x in enumerate(ids[:k], 1) if x in expected and x not in ids[: i - 1]]
    ideal = sum(1 / log2(i + 1) for i in range(1, min(k, len(expected)) + 1))
    return dict(
        recall=len(positions) / len(expected),
        precision=len(positions) / k,
        rr=1 / positions[0] if positions else 0,
        ndcg=sum(1 / log2(i + 1) for i in positions) / ideal,
    )


async def compare(m, semantic):
    known = {}
    for source in {s for _, s, _ in CASES}:
        rows = (await m.search(Query(mode="timeline", source=source, limit=50))).hits
        known[source] = {r.id: r for r in rows}
    modes = (
        ["recent", "lexical", "semantic", "hybrid"] if semantic else ["recent", "lexical", "hybrid"]
    )
    results = {}
    for mode in modes:
        scores = []
        misses = []
        for number, (question, source, labels) in enumerate(CASES, 1):
            expected = {i for i, r in known[source].items() if any(x in r.body for x in labels)}
            assert expected, (number, labels)
            q = Query(
                query=question, source="message" if mode == "recent" else source, mode=mode, limit=3
            )
            start = perf_counter()
            result = await m.search(q)
            elapsed = 1000 * (perf_counter() - start)
            if semantic and mode in ("semantic", "hybrid"):
                assert result.semantic == "complete", result.error
            size = 0
            ids = []
            for row in result.hits:
                cost = len(row.model_dump_json().encode())
                if size + cost > 4096:
                    break
                size += cost
                original = known[q.source].get(row.id)
                assert original and original.body == row.body and original.parent == row.parent
                ids.append(row.id)
            score = metrics(ids, expected)
            if not score["recall"]:
                misses.append(number)
            scores.append(
                dict(**score, ms=elapsed, empty=int(not ids), bytes=size, verified_refs=len(ids))
            )
        results[mode] = {
            key: round(mean(r[key] for r in scores), 4)
            for key in scores[0]
            if key != "verified_refs"
        }
        results[mode].update(misses=misses, verified_refs=sum(r["verified_refs"] for r in scores))
    return results
