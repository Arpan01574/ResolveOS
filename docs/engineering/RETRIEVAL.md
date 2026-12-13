# ResolveMemory retrieval

[Documentation](../README.md) · [Development](DEVELOPMENT.md)

## Local provider

The [Sentence Transformers MiniLM model card](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2)
describes an English sentence encoder with a 256 WordPiece input limit and
Apache-2.0 license. We use the [publisher's ONNX export](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/tree/1110a243fdf4706b3f48f1d95db1a4f5529b4d41/onnx)
at revision 1110a243fdf4706b3f48f1d95db1a4f5529b4d41. The graph is 90,405,214 bytes
and tokenizer.json is 466,247 bytes. Preparation verifies both SHA-256 values.
Downloaded bytes stay in .resolve_cache/ under the checkout. No startup or search
operation fetches files. Use the repository root as the working directory.

```sh
uv sync --locked --group semantic
uv run --locked --group semantic python -m resolveos.memory prepare
```

The provider uses CPUExecutionProvider, two intra-op threads, ONNX Runtime 1.32.0,
tokenizers 0.23.3 and NumPy 2.5.5. It validates 384 dimensions on loading and on
output. No GPU, remote Python or hosted inference. A lazy process singleton
serializes inference in worker threads. Each batch accepts 1–16 nonempty inputs
up to 10,000 characters. WordPiece windows have up to 254 payload tokens plus
CLS and SEP. Masked pooling sums nonpadding hidden states over all windows
and L2 normalizes. This equals normalizing the mean for a single window.
Pooling long messages trades away local specificity. Empty, nonfinite,
incorrectly sized and non-unit vectors fail validation.

Cold load and one query took 855.68 ms. The next query took 13.27 ms. A first
27-row batch including index writes took 495.98 ms on this Windows installation.
These are single observations. See [evaluation](../evaluation/MEMORY_EVALUATION.md).

## Ingest and refresh

An admin may load exactly operations.md or requests.md via the CLI. The source
mapping checks the normalized digest, approval and effective time independently.
Operations contains the approved fictional policy and its effective date. Requests is a
draft. The internal Submission contract accepts reviewed plain text, Markdown
or JSON values, never arbitrary file paths. Normalization uses NFC, LF, edge
trimming and sorted JSON keys. Canonical input is limited to 64 KiB.
The append-only history uses a transaction advisory lock per scoped document
key. Repeating the latest identical submission returns the same revision.
Approval changes require an explicit predecessor when an authoritative version
exists. Drafts and disputed submissions cannot replace it.

Chunks follow headings, then paragraph, line and word boundaries where possible.
The default 225-byte conservative target and up to 32 bytes of overlap leave
room for special tokens even without the model. Overlap skips partial words.
Offsets refer to normalized Unicode text. This produces short passages and
can split a rule from an exception. Check neighboring text in the original.

Use the [operator commands](../../README.md) to run index after ingest or messages.
Each transaction handles up to 128 visible sources. Repeat while more is true
and progress is being made. Use index --rebuild --offset 0, then offsets
128, 256 and so on over a quiescent corpus for a forced refresh. The search
projection reads original rows directly. Only embeddings are materialized.
A content change breaks the digest join immediately. Interrupted transactions
can be retried. Missing or failed rows are eligible for another batch. Address
sensitive sources through authorized review. Do not loop on failing batches.

The model key includes repository, commit and pooling convention. Change the
key and explicitly reindex for changes to any of these. Keep incompatible rows
out of retrieval and retire them separately under DBA control. Different
dimensions require a reviewed migration and a new index population. No reuse
of another tenant's vectors.

## Search semantics

* Scope is one authorized issue and its organization's shared archive. Apply
  source, visibility, category, state, version, approval and timestamp filters
  in SQL. Only engineers and admins see events or event evidence. Recall
  time filters use [after, before). For archive effective time use as_of.
  A newer effective approval or revocation ends applicability of the old
  revision even after the replacement expires. Drafts do not participate.
  History and explicit page-in can return inactive revisions with active=false.
  Policy mode restricts to approved, applicable policy. It cannot decide which
  of several independently keyed policies governs a particular case.
* Exact lookup supports source IDs, parent, issue, request and execution IDs,
  references, states, headings and literal substrings. Timeline and recent
  order by occurrence, then resolve ties deterministically. Exact queries
  may return full bounded messages. Ranked excerpts are capped at 600 characters.
* Lexical search constructs a bound OR query from up to 40 terms, removes
  common question words and uses simple PostgreSQL FTS and ts_rank_cd. It
  favors literal terms. Technical punctuation can split terms. Use exact for
  identifiers. Semantic ordering is descending 1 minus pgvector cosine distance.
  Exact vector scan avoids approximate post-filter loss at this scale. HNSW
  adds graph memory and build cost. IVFFlat requires representative training
  and probe tuning. Neither is warranted by this small benchmark.
* [Reciprocal Rank Fusion](https://cormack.uwaterloo.ca/cormacksigir09-rrf.pdf)
  sums 1/(60 + one-based rank) once per source ID per list. Hybrid includes
  lexical and semantic lists and a literal list for identifier-shaped queries.
  The configurable default pool is 25, with at most 100 candidates per list.
  Authority and recency break ties, then body and ID. Context priority gives
  additional weight to pins and current policies. Scores do not measure truth.
* Semantic coverage is complete, partial, unavailable or unused. Query failures
  and incomplete indexes are explicit. Unavailable semantic search attempts
  lexical fallback. Hybrid retries literal retrieval once when no lexical or
  exact match exists and cosine support is below 0.25. This configurable
  heuristic has no calibrated correctness interpretation.
* Quality flags prioritize open conflicts, degradation, empty results, inactive
  revisions and weak semantic support. Otherwise results are sufficient by the
  implemented heuristic. Review the cited source, inspect both conflict records
  or seek clarification. No external searches run. Telemetry records counts,
  scope, mode, duration, model and errors without query or document content.
