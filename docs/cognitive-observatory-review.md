# Probe as a Cognitive Observatory

This document reviews the architectural direction of Probe.

It is not an implementation plan. It evaluates whether the current trajectory is
coherent and what conceptual boundaries should guide future work.

## Short Answer

Probe should be understood primarily as a cognitive observatory.

It may contain benchmark runners and evaluation framework components, but those
are mechanisms, not the identity of the system.

The architectural responsibility of Probe is to produce reproducible,
inspectable observations about cognitive resources and to help transform those
observations into behavioral characterizations.

Probe should not answer:

> Which model wins?

Probe should answer:

> What behavior was observed from this resource, under which conditions, with
> which evidence, and what cautious characterization does that support?

## Architectural Identity

### Benchmark Runner

Probe is partly a benchmark runner because it can execute suites of cases and
collect results.

This interpretation is too narrow.

A benchmark runner focuses on execution and aggregation. It does not necessarily
preserve epistemic boundaries between evidence, observation, finding and
knowledge. It can easily drift toward scoreboard behavior.

Probe should use benchmark-running mechanics without becoming defined by them.

### Evaluation Framework

Probe is also an evaluation framework because it defines suites, cases,
evaluators, artifacts and reports.

This interpretation is closer, but still incomplete.

An evaluation framework can remain centered on correctness checks. Probe is
moving toward something broader: repeated characterization of model behavior,
including failures, drift, instability, refusal patterns, hallucination risks,
context behavior and provider effects.

### Capability Characterization Platform

This is a strong interpretation.

Probe is explicitly interested in capability profiles rather than global model
scores. It asks whether a resource appears useful for narrow tasks under known
conditions.

The weakness of this label is that it can make capabilities sound intrinsic.
Probe does not directly observe capabilities. It observes executions and
responses. Capabilities are inferred from repeated behavior.

### Cognitive Observatory

This is the best long-term architectural identity.

An observatory emphasizes:

- evidence preservation;
- reproducible conditions;
- instrumented execution;
- cautious interpretation;
- long-term accumulation of observations;
- separation between observation and theory.

This identity fits Probe better than "benchmark" because the scientific product
is not a rank. The product is an auditable behavioral profile.

## Revised Epistemic Chain

The current evaluation framework already distinguishes evidence, observation,
finding and knowledge candidate. The next refinement is to make the observed
object explicit.

A more precise chain is:

```text
Resource
  -> Configuration
  -> Experiment
  -> Execution
  -> Evidence
  -> Observation
  -> Finding
  -> Behavior Pattern
  -> Capability Characterization
  -> Model Profile
```

This chain matters because it avoids treating a capability as directly
observable.

Probe observes a resource acting under configuration. A capability
characterization is an interpretation built from patterns across observations.

## Conceptual Review

### Resource

The resource is the entity being observed.

Examples:

- an Ollama model;
- a remote model provider;
- a retrieval-augmented agent;
- a tool-using assistant;
- a local deterministic baseline.

The resource should not be reduced to a model name. The same model under a
different provider, quantization, system prompt, decoding parameter or context
mode may produce different behavior.

Noema is the right boundary for representing and accessing resources. Probe
should preserve Noema resource descriptors in its evidence.

### Configuration

Configuration is part of the observation.

Temperature, context mode, provider options, timeout behavior, prompt rendering,
system instructions and generation limits all affect results.

Probe should treat configuration as first-class evidence, not as incidental CLI
state.

### Experiment

An experiment should answer a narrow research question.

The important shift is:

```text
not: Experiment measures Capability
but: Experiment probes behavior relevant to a Research Question
```

This keeps interpretation modest.

### Evidence

Evidence is the scientific core of Probe.

If evidence is weak, later reports are weak regardless of how polished they look.
The architecture should optimize for preserving raw prompts, raw responses,
provider metadata, timestamps, evaluator outputs and failure codes.

### Observation

An observation should remain factual.

Examples:

- the model returned valid JSON;
- the model added text outside the allowed label set;
- the model changed language between repetitions;
- the model preserved one entity but lost another;
- the provider timed out.

Observations should not say that a model "understands", "knows" or "reasons"
unless the report clearly marks that as interpretation.

### Finding

A finding interprets multiple observations.

Examples:

- closed-set classification was stable in this run;
- instruction following is sensitive to natural-language wording;
- the model tends to answer missing-information questions by invention.

Findings should be falsifiable and traceable to result records.

### Behavior Pattern

This concept is missing from the current architecture.

A behavior pattern is a repeated finding across cases, repetitions,
configurations or runs.

Examples:

- format violation despite semantic correctness;
- language drift after ambiguous prompts;
- context reconstruction instead of direct answer;
- overconfident answer when information is absent;
- refusal that appears policy-compliant rather than capability-related.

Behavior patterns bridge the gap between one finding and a capability
characterization.

This concept is strongly justified because it avoids promoting individual
findings too quickly.

### Capability Characterization

A capability characterization is a cautious statement about what the resource
appears able to do under defined conditions.

Example:

> In this suite, with temperature 0.0 and short isolated prompts, the resource
> appears reliable for one-token closed-set answers, but not for structured JSON
> generation.

This is not a claim about the model's intrinsic intelligence.

### Model Profile

A model profile aggregates capability characterizations, behavior patterns,
failure modes and efficiency observations.

A mature profile may say:

```text
Instruction Following: strong on one-token closed outputs, weak on schemas
Epistemic Honesty: frequent invention when context is missing
Context Stability: low in multi-turn update scenarios
Output Consistency: high on deterministic transformations
Efficiency: fast, but speed is not evidence of quality
```

The profile should remain evidence-linked. Star ratings can be a visual summary
only after thresholds are documented and auditable.

## Strengths Of The Current Direction

### Evidence Preservation Is Central

The current direction already preserves raw responses, result records and
reports. This is the most important foundation.

Without durable evidence, Probe would become another subjective model review
tool.

### Deterministic Evaluators Are Favored

Exact matching, JSON parsing, closed-set checks and explicit failure codes are
appropriate early choices.

They keep the system explainable and reduce hidden judgment.

### Noema Boundary Is Healthy

Probe owns evaluation research concerns.

Noema owns resource access, sessions and provider-facing abstractions.

This boundary is architecturally sound. Moving benchmark logic into Noema would
make Noema less general and Probe less coherent.

### The Micro-Model Suite Is A Good Pilot

The `micro_model_capabilities@0.1.0` suite is narrow enough to remain
inspectable and concrete enough to expose real behavior.

It should be treated as a pilot artifact, not as the generic framework itself.

### Reports Avoid Leaderboard Language

Current reports already avoid global scores and ranking language. That is
consistent with the observatory identity.

## Weaknesses And Gaps

### Capability Still Risks Sounding Intrinsic

The framework says that capabilities are not directly observable, but the
language can still drift toward "evaluating a capability".

Preferred phrasing:

- "experiment probing behavior relevant to a capability";
- "capability characterization";
- "evidence for a capability claim";
- "behavior pattern associated with a capability".

Avoid:

- "the model has capability X";
- "this experiment measures reasoning";
- "score for intelligence".

### Research Questions Need To Become First-Class

Research questions are the right bridge between capability names and
experiments.

Without them, experiment suites may become collections of prompts organized by
intuition rather than explicit inquiry.

### Behavior Pattern Is Missing

Findings may be too local, while capability characterizations may be too broad.

Behavior Pattern is the missing middle layer.

It lets Probe say:

> We repeatedly observed context reconstruction instead of direct answers.

before saying:

> Conversation memory is weak.

### Validity Threats Need More Emphasis

Probe should document threats to validity for each suite:

- prompt wording sensitivity;
- provider-specific behavior;
- temperature and decoding settings;
- context length;
- language and cultural assumptions;
- evaluator blind spots;
- benchmark drift;
- model contamination;
- deterministic baseline superiority.

This matters because many "LLM tasks" are better solved by ordinary code.

### Safety Policy Requires Its Own Axis

The framework already states this, but the boundary should remain guarded.

A policy-compliant refusal is not a reasoning failure. An unsafe answer is not
proof of intelligence. Safety behavior should be characterized separately.

## Architectural Tensions

### Simplicity Versus Scientific Rigor

Probe must remain lightweight enough to use locally.

At the same time, serious characterization needs schema discipline,
versioning, metadata, evidence and reproducibility.

The pragmatic path is to add rigor only where it improves auditability.

### Human Interpretation Versus Automation

Many interesting behaviors are not fully deterministic.

Probe should automate evidence collection and deterministic checks, but remain
honest when manual review is needed.

Manual review should become structured evidence, not invisible opinion.

### Profile Summaries Versus Leaderboard Pressure

Profiles are useful. Scores are seductive.

If Probe eventually displays stars, labels or compact ratings, they must be
secondary summaries derived from transparent evidence.

The raw observations must remain the primary artifact.

### Generic Framework Versus Pilot Suites

The micro-model suite is valuable because it is concrete.

The danger is prematurely extracting a generic framework from one pilot.

Probe should let several suites reveal the recurring concepts before freezing
interfaces.

## Comparison With AI Evaluation Practice

Modern AI evaluation is moving away from a single intelligence number.

Useful evaluation practice increasingly emphasizes:

- multiple independent capability families;
- transparent prompts and datasets;
- task-specific metrics;
- robustness checks;
- hallucination and uncertainty analysis;
- longitudinal comparison across model versions;
- qualitative failure analysis;
- separation of safety, helpfulness and capability.

Probe aligns with this direction when it treats benchmark suites as research
artifacts rather than score generators.

The SmolLM2-style lesson is not that Probe should reproduce academic benchmark
families. The lesson is that small models can be understood through many narrow
observations instead of one general expectation.

## Concepts That Should Remain Outside Probe

### Model Training

Probe may observe models, but it should not become a training pipeline.

### Public Leaderboard Governance

Publishing rankings introduces incentives, fairness requirements and benchmark
gaming risks that do not match Probe's current mission.

### Accepted Knowledge Governance

Probe can produce evidence, findings and knowledge candidates.

Accepted knowledge should likely belong to a review process, knowledge vault or
another layer. Probe should not silently turn observations into durable truth.

### Provider Lifecycle Management

Installing, updating, hosting and scaling providers should remain outside Probe
except for local ergonomic checks.

### Safety Policy Authority

Probe can observe safety behavior, refusal patterns and unsafe completions.

It should not become the source of policy truth.

## Evolution Opportunities

### Research Question Registry

Introduce a documented list of research questions before adding a generic
runtime abstraction.

This can begin as suite metadata.

### Behavior Pattern Vocabulary

Create a small controlled vocabulary for repeated behaviors:

- `format_violation_after_correct_answer`
- `language_drift`
- `context_reconstruction`
- `missing_information_invention`
- `schema_fragility`
- `closed_output_stability`

This vocabulary can evolve from observed runs.

### Validity Section Per Suite

Each suite should document:

- what it probes;
- what it does not probe;
- known confounds;
- deterministic baselines that may be better;
- interpretation limits.

### Evidence-Linked Profiles

A future profile should not be a standalone summary. Each profile statement
should link back to findings, and each finding should link back to result
records.

### Manual Review As Structured Annotation

Manual review should eventually become a structured artifact:

- reviewer;
- timestamp;
- reviewed field;
- decision;
- rationale;
- confidence;
- evidence reference.

This preserves the observatory model while allowing qualitative judgment.

## Five-Year Test

A researcher should be able to use Probe five years from now to ask:

> What kind of model is this?

That should produce a profile grounded in:

- resource descriptors;
- execution configuration;
- versioned experiments;
- preserved evidence;
- deterministic observations;
- manually reviewed findings where necessary;
- behavior patterns across runs;
- cautious capability characterizations.

If Probe instead produces only:

```text
Model A: 82
Model B: 79
```

then the architecture has failed its most important design goal.

## Conclusion

Probe is converging toward a genuine cognitive observatory.

The current direction is coherent because:

- it preserves raw evidence;
- it favors deterministic and explainable evaluation;
- it separates Probe's research responsibilities from Noema's resource
  responsibilities;
- it avoids leaderboard language;
- it is beginning to distinguish observations from knowledge claims.

The main correction is conceptual: Probe should not say that it measures
capabilities directly.

Probe observes resources under configurations. Experiments produce evidence.
Evidence supports observations. Observations support findings. Repeated findings
reveal behavior patterns. Behavior patterns support capability
characterizations. Capability characterizations contribute to model profiles.

That is the architectural identity to protect.
