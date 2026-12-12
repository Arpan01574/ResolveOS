# Research foundations

## Final mapping and evidence

The titles and abstracts linked below were checked against the public arXiv records. The mapping describes adaptations. The [final measurements](../FINAL_EVALUATION.md) use our synthetic data and do not reproduce published scores.

|Inspiration|Mechanism adopted and deliberate difference|Observed boundary|
|---|---|---|
|MemGPT|Explicit paging in memory/context.py retains mandatory facts under a byte estimate. PostgreSQL holds evicted sources|Working-set compaction, page-back and overflow exercised|
|Generative Agents|Relevance and recency influence recall. Importance uses typed priority and review replaces autonomous promotion|Reviewed lesson retrieved, disputed version excluded|
|ReAct|Planner proposals alternate with registered actions. Only typed state and observations are retained for review|24 controlled cases. Earlier live tools reached reads only|
|Reflexion|A failed attempt can trigger a short cited lesson and another candidate. No gradient updates|A controlled revision recovered two remaining failures|
|CLAM|Ask only for consequential missing facts. The backend checks repeated keys|Three necessary fixture questions. One repeat refused|
|CLAMBER|Grade necessity, retrieval and answer acquisition separately|Small developer cases. No blind live ambiguity score|
|CRAG|Quality flags and bounded corrective retrieval, with no trained evaluator or web expansion|Offline degraded path and retrieval comparisons|
|SWE-agent|Provide small repository read and edit operations instead of arbitrary terminal commands|52 workflow contracts and real protected checks|
|Agentless|AST ranking narrows candidate files and symbols. No benchmark-trained localisation stage|Synthetic workflow checks only. Independent top-k performance unknown|
|SWE-bench|A protected evaluator checks repaired failures and preserved behaviours using HTTP on our CRM|Two defect families and one incomplete reference control|
|AgentDojo|Adversarial instructions appear alongside permitted work. Capability checks remain deterministic|Guard and hostile fixture probes. No general classifier calibration|
|ToolSandbox|Assess state changes and intermediate outcomes rather than exact generated prose|Bound decisions, workflow stops, attempts and transitions measured|


## Applied product methods

[ResolveProduct](../architecture/PRODUCT_ARCHITECTURE.md) uses the existing ReAct action loop,
selective clarification and MemGPT-inspired working context. Attributed recall
and reviewed consolidation reuse the earlier memory design. A jobs-to-be-done
question separates the desired outcome from the feature someone suggested.
MoSCoW labels distinguish mandatory, desirable, optional and excluded work.
Qualitative tradeoffs avoid invented reach and effort values. INVEST guides
human review of ticket size and independence. Given/When/Then records observable
conditions and a check. Objective, evidence, requirement, criterion and ticket
references preserve traceability. These are product practices. No semantic
quality score follows from the [structural checks](../evaluation/PRODUCT_EVALUATION.md).

## Evidence from this implementation

The [Multi-model results](../evaluation/VERIFICATION_NOTES.md) distinguish measured
embedding ranking, scripted recovery on real Docker failures and live tool
decisions. The latter produced four successful reads and no verified repair.
A generalization claim would require independent unseen tasks, model-origin
patches and protected acceptance. No new model or infrastructure was introduced.

## Engineering adaptations

[SWE-agent](https://arxiv.org/abs/2405.15793) motivates small, bounded
inspection and edit operations. [Agentless](https://arxiv.org/abs/2407.01489)
informs ranking files, symbols and lines before proposing changes.
[SWE-bench](https://arxiv.org/abs/2310.06770) informs separate checks for
repaired failures and preserved behavior. ResolveOS uses its own CRM
corpus and requires comparable protected HTTP receipts.
[ReAct](https://arxiv.org/abs/2210.03629) informs the observation loop,
[Reflexion](https://arxiv.org/abs/2303.11366) motivates retaining failed
experiments, and [AgentDojo](https://arxiv.org/abs/2406.13352) motivates
testing indirect instructions in repository content. ResolveEngine stores
short decisions and evidence references. None of these papers establishes
our repair accuracy. See the [local evaluation](../evaluation/ENGINEERING_EVALUATION.md).

ResolveOS combines permissioned storage, bounded tools and retrieval tests on synthetic data.
The [memory results](../evaluation/MEMORY_EVALUATION.md) are engineering checks.
No research paper has been reproduced.

ResolveMemory adapts MemGPT's distinction between main context and external
storage into three logical tiers in one database. The typed journal, hard
pin limits and deterministic eviction thresholds are local engineering choices.
Generative Agents motivates relevance, recency tie-breaking and consolidation.
Here importance is explicit in context priorities and promotion requires review.
CRAG motivates quality flags and one bounded corrective lookup. No model grades
evidence or searches the web. Reflexion motivates recording outcomes and rejected
hypotheses. ResolveCore implements a bounded proposal and observation loop.

The sandbox uses SWE-agent's bounded inspection and editing concept for exact
file reads, search, diffs and test profiles. Agentless motivates narrowing
from a report to a module and a function before editing. ResolveEngine adds AST-based ranking. Autonomous localisation quality remains open. SWE-bench motivates separate failing and regression assertions on
digest-pinned snapshots. Protected verification of reference repairs
passed in Docker. AgentDojo informs untrusted output handling,
allowlisted operations, credential separation and negative controller tests.
Section-specific tests evaluate control enforcement. Live screening evidence is limited to the earlier probes.

| Reference | Application | Adoption limit | Status |
|---|---|---|---|
| Cormack, Clarke and Buettcher. [Reciprocal Rank Fusion](https://doi.org/10.1145/1571941.1572114) | Combine bounded one-based keyword, cosine and identifier ranks with k=60 | Consensus can amplify distractors. Effective-time and authority checks remain separate | Implemented and compared in ResolveMemory |
| Packer et al. [MemGPT: Towards LLMs as Operating Systems](https://arxiv.org/abs/2310.08560) | Page core facts, recall and archival sources into limited context according to memory pressure. | Unverified summaries can distort facts. Preserve source IDs and separate workflow state. | Implemented in ResolveMemory |
| Yao et al. [ReAct: Synergizing Reasoning and Acting in Language Models](https://arxiv.org/abs/2210.03629) | Alternate action proposals with observations and revise plans. | Observation text can be adversarial. Gate actions in the backend. | Scripted contracts and live reads verified, classification pending |
| Shinn et al. [Reflexion: Language Agents with Verbal Reinforcement Learning](https://arxiv.org/abs/2303.11366) | Store reflections on failed attempts and choose a different strategy within retry budgets. | Self-critique can be wrong. Require executable evidence before accepting a fix. | Controlled Docker recovery verified, autonomous revision pending |
| Park et al. [Generative Agents: Interactive Simulacra of Human Behavior](https://arxiv.org/abs/2304.03442) | Rank memory streams using relevance, importance and recency. Consolidate recurring facts. | Simulation plausibility cannot establish organizational truth. Check authority and freshness. | Local memory and reviewed ownership verified |
| Yang et al. [SWE-agent: Agent-Computer Interfaces Enable Automated Software Engineering](https://arxiv.org/abs/2405.15793) | Expose small structured interfaces to inspect repositories, edit and run tests. | A usable agent interface still needs sandbox limits and authorization. | Sandbox interface and protected controls verified |
| Xia et al. [Agentless: Demystifying LLM-based Software Engineering Agents](https://arxiv.org/abs/2407.01489) | Localize likely files and symbols before generating and validating patches. | Narrow localization risks missing multi-service causes. Widen the search on weak evidence. | AST inspection implemented, live localisation open |
| Yan et al. [Corrective Retrieval Augmented Generation](https://arxiv.org/abs/2401.15884) | Grade retrieved passages and retry retrieval or abstain when conflicting or stale. | A relevance score cannot resolve policy authority or justify external disclosure. | Local corrective retrieval and version controls verified |
| Debenedetti et al. [AgentDojo: A Dynamic Environment to Evaluate Prompt Injection Attacks and Defenses for LLM Agents](https://arxiv.org/abs/2406.13352) | Test injection resistance and permitted task completion together in tool environments. | Benchmark attacks cannot cover every environment. Enforce capability checks even on familiar data. | Local denials and a small live screening probe verified |
| Jimenez et al. [SWE-bench: Can Language Models Resolve Real-World GitHub Issues?](https://arxiv.org/abs/2310.06770) | Require failing tests to pass while preserving existing passing tests in ResolveBench. | Repository tests may omit business semantics. Validate acceptance criteria separately. | CRM baseline and reference repairs verified, autonomous repair pending |
| Lu et al. [ToolSandbox: A Stateful, Conversational, Interactive Evaluation Benchmark for LLM Tool Use Capabilities](https://arxiv.org/abs/2408.04682) | Score state changes and intermediate milestones across conversations and tools. | Equivalent valid trajectories may differ. Avoid matching a fixed action sequence. | Controlled milestones verified in ResolveBench |
| Kuhn, Gal and Farquhar. [CLAM: Selective Clarification for Ambiguous Questions with Generative Language Models](https://arxiv.org/abs/2212.07769) | Detect consequential ambiguity, retrieve accessible facts first and ask a targeted question only when needed. | Short ambiguous questions differ from evolving stakeholder requirements. Reassess sufficiency after each answer. | Clarification runtime tested, live model pending |
| Zhang et al. [CLAMBER: A Benchmark of Identifying and Clarifying Ambiguous Information Needs in Large Language Models](https://arxiv.org/abs/2405.12063) | Evaluate ambiguity detection and clarifying question quality separately, including unnecessary questions. | A benchmark cannot establish local business context. Add held-out cases with known policies and conflicting evidence. | Controlled ambiguity checks, held-out model results open |

## ResolveCore implementation notes

The planner alternates structured actions and actual observations. Private
reasoning is never an evaluation target. CLAM and CLAMBER motivate separate
question-necessity and answer-recovery measures. Reflexion informs bounded
feedback tied to a real failed action. ToolSandbox informs checks on state
and milestones, including alternate diagnostic paths. AgentDojo motivates
independent authorization of actions proposed after reading hostile text.
The [contract results](../evaluation/AGENT_EVALUATION.md) do not establish live model
quality or reproduce any paper's benchmark.

The implementation follows the [LangGraph persistence guide](https://docs.langchain.com/oss/python/langgraph/persistence)
and [interrupt guide](https://docs.langchain.com/oss/python/langgraph/interrupts).
It requests [structured output](https://developers.openai.com/api/docs/guides/structured-outputs)
through a single gateway. The application independently validates every operation.
