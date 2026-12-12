# ResolveMemory evaluation

## Integrated rerun

All eight exercises and the 20-query CPU embedding benchmark ran with
permission filters applied before ranking. Semantic and hybrid recall@3
were 0.9167 with precision 0.35. MRR remained 0.875 and 0.7667 respectively.
All six mandatory entries survived compaction. Twelve isolation probes
disclosed nothing. Direct proof access, private lesson lookup, search
and revision visibility have additional regression coverage. See the
[combined evaluation](VERIFICATION_NOTES.md).

Run against a dedicated disposable PostgreSQL test endpoint following
[development setup](../engineering/DEVELOPMENT.md). The harness uses only the ResolveOS test
cluster, creates its own database and removes it afterward. It never runs
candidate code or writes a resolution to an application database.

```sh
uv run --locked --group semantic python -m resolveos.memory prepare
uv run --locked --group semantic python -m evaluation_fixtures.memory.runner
uv run --locked python -m evaluation_fixtures.memory.runner --offline
```

The default run requires real CPU inference and complete vector coverage.
Offline mode explicitly omits semantic comparison, uses a failing provider
and exercises degraded retrieval. Ordinary pytest covers offline report
generation and deterministic vector mechanics. The separate semantic CI job
prepares and runs the real model. No hosted CI run has been observed.

## Twenty retrieval questions and eight demonstrations

Protected labels in evaluation_fixtures/memory/metrics.py match canonical
source text to dynamically assigned IDs. The harness asserts each relevant
set is nonempty. Eleven questions target archive chunks and nine target
messages, structured records or evidence. Topics include calling hours,
currency, payment states, dates, productivity, the original report, a prior
answer, technical identifiers, rejected hypotheses and contradictory requests.
The fixture includes a long irrelevant suffix, private lookalikes, policy
revisions, a lesson and unapproved statements. No label text is appended to
the query. The tests use a known source-type filter for the three search
systems. This is an advantage over unconstrained search. Recent history
always takes the newest messages. Each method has three slots and a 4,096-byte
serialized result budget, with the same authorized scope.

| Method | Recall@3 | Precision@3 | MRR@3 | nDCG@3 | Empty | Mean ms | Mean bytes | Matched sources |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Recent | 0 | 0 | 0 | 0 | 0% | 6.00 | 2121 | 60/60 |
| PostgreSQL FTS | .6167 | .2500 | .5417 | .5529 | 15% | 7.52 | 1166 | 35/35 |
| MiniLM and pgvector | .9167 | .3500 | .8750 | .8739 | 0% | 21.46 | 1949 | 60/60 |
| Hybrid | .9167 | .3500 | .7667 | .7877 | 0% | 23.11 | 1964 | 60/60 |

Recall divides distinct relevant retrieved IDs by all relevant IDs for that
question. Precision divides by three, including unfilled slots. Reciprocal
rank is zero for a miss and otherwise the inverse rank of the first hit.
Binary DCG discounts by log2(rank+1) and divides by ideal DCG. Means weight
questions equally. Empty relevance sets are excluded from relevance scoring.
Source checks compare returned IDs, bodies and parent IDs to the authorized
timeline. A correct citation may still be irrelevant. Latencies include
service access checks and database work. No paid API calls occurred.

Recent history missed all targets because of 24 late distractors. FTS missed
seven questions, including the evening paraphrase. Semantic search missed
question 4 about what qualifies as a collection. Hybrid recovered that case
but missed question 14 about the office that supplied a spreadsheet. Many
distractors contain “office” and gain reciprocal rank for lexical overlap.
Fusion tied semantic recall and had lower first-hit ranking quality. This
small development set has no independent held-out split. Short overlapping
chunks, substring labels, known source types, artificial distractors and
machine load limit generalization. Do not infer statistical superiority.

## Demonstration checks

| Case | Observed outcome |
|---|---|
| A | Recreated the service and database engine. Recovered the reporting-period reply by its original message and question evidence IDs. A stale proposal was rejected |
| B | The evening-contact question returned the 19:00 boundary in OUTBOUND v1 at rank 2. Confirmed the original text, revision and effective date. Exact and lexical OUTBOUND queries also succeeded |
| C | One structured pair with distinct actors retained both export scopes and an open dispute. Context included both claims and the conflict |
| D | 16,953 estimated tokens before compaction, 3,850 after, 3,900 available in a 9,000 window. 31 optional block evictions. All six required IDs and the checked evidence reference remained. Recovered an evicted message. A 100-token allowance detected overflow |
| E | Existing controller artifact 5ab62e8c-6182-44f0-a492-f31996b01444 retained INFRASTRUCTURE_ERROR, null exit and zero failed checks. Failed-test promotion rejected. Separate synthetic FAILED record validated and retrieved in pytest |
| F | As-of retrieval selected v1, current retrieval selected v2 and draft v3 did not replace it |
| G | 12 cross-tenant, peer and scoped retrieval checks, zero unauthorized disclosures observed |
| H | Pending lesson, engineer denied promotion, admin reviewed it and retrieved the private archive entry with its candidate ID |

Remaining context fraction was 22.71%. The required IDs were the issue,
constraint, observation, conflict and both claims. Assembly took 70.80 ms
including 0.70 ms for deterministic compaction. Counts use byte estimates,
not a future provider's billing tokenizer. Duplicate blocks count separately
in evictions. Re-ingestion returned the original receipt and an unavailable
provider preserved lexical results. Checks fail the run on unexpected outcomes.
The existing unassigned infrastructure artifact is accepted only by explicit
operator binding. A clean checkout uses a labeled synthetic failure instead.
These scenarios give bounded evidence about the tested cases only.
