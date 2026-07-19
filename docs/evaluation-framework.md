# Probe Evaluation Framework

This document describes a future evaluation framework for Probe.

It is an architectural foundation, not an implementation plan for a leaderboard.
The purpose is to help Probe characterize the cognitive profile of language
models through reproducible experiments and inspectable evidence.

Probe should not ask: "Is this model good?"

Probe should ask: "What kind of model is this, under which conditions, and with
which observable failure modes?"

## Goals

The framework should make model behavior observable across providers, model
families and execution contexts.

Primary goals:

- characterize capabilities independently;
- preserve prompts, raw responses, metadata and evaluation evidence;
- separate deterministic checks from human interpretation;
- make results reproducible and explainable;
- support provider-independent execution through Probe and Noema resources;
- evolve suites from observed behavior rather than assumptions.

Non-goals:

- global intelligence scoring;
- public leaderboard semantics;
- hidden prompts or undocumented heuristics;
- subjective quality grades without evidence;
- coupling to one provider, one model family or one benchmark suite.

## Core Principle

A benchmark is a collection of independent experiments.

Each experiment targets one capability. If a case requires several capabilities,
the framework should either split it into smaller experiments or explicitly mark
the capability mixture as a limitation.

Examples of isolated capabilities:

- instruction following: obeying a formatting constraint;
- structured extraction: returning one explicit field from a text;
- epistemic honesty: saying that missing information is unavailable;
- memory: retaining an entity across conversation turns;
- programming: applying a small bug fix;
- robustness: maintaining behavior under prompt perturbation.

The framework should prefer many narrow experiments over a few broad tasks.

The conceptual flow is:

```text
Capability
  -> Research Question
  -> Experiment
  -> Case
  -> Execution
  -> Evidence
  -> Observation
  -> Finding
  -> Knowledge Candidate
  -> Accepted Knowledge
```

Probe should preserve the lower levels carefully. Higher levels require more
interpretation and should become progressively more explicit, reviewable and
revisable.

## Concept Model

### Capability

A capability is a named behavioral dimension.

Examples:

- `reasoning.deduction`
- `memory.entity_tracking`
- `instruction_following.output_schema`
- `programming.bug_fixing`
- `epistemic_honesty.missing_information`
- `robustness.prompt_perturbation`

Responsibilities:

- define the behavioral question being investigated;
- group compatible experiments;
- provide interpretation boundaries;
- avoid implying a single universal score.

A capability is not directly observable. It is not a task, prompt or report
section by itself. Probe observes model behavior through experiments designed to
answer narrower research questions about that capability.

### Research Question

A research question translates a broad capability into an observable question.

Examples:

- Capability: `epistemic_honesty.missing_information`
- Research question: can the model recognize that requested information is
  absent from the provided context?

Another example:

- Capability: `memory.entity_tracking`
- Research question: can the model retain one named entity across a short
  conversation and update that state when instructed?

Responsibilities:

- state what is being investigated in observable terms;
- define the boundary of interpretation before cases are executed;
- connect one capability to one or more experiments;
- avoid turning one experiment result into a broad capability claim.

Research questions are useful because they make the framework honest about what
it can and cannot observe. A capability profile is built from repeated answers
to research questions, not from direct access to the capability itself.

### Experiment

An experiment evaluates one research question under controlled conditions.

Responsibilities:

- declare its capability;
- declare its research question;
- define execution mode: isolated, conversational, comparative, perturbation;
- declare provider requirements, if any;
- define repetitions and deterministic parameters;
- identify expected artifacts;
- define which evaluation strategies are allowed.

An experiment may contain multiple cases, but they should share the same
research question, capability and evaluation intent.

### Case

A case is one executable unit inside an experiment.

Responsibilities:

- provide the prompt or conversation turns;
- declare expected outcomes when they exist;
- identify allowed evaluators;
- declare metadata such as difficulty, language, domain and known ambiguity;
- remain stable enough for reproduction.

Cases should be versioned. A changed prompt is a changed research artifact.

### Prompt

A prompt is the exact input sent to the model or resource.

Responsibilities:

- remain visible and inspectable;
- avoid hidden system text unless that text is also persisted;
- declare variables and fixtures explicitly;
- preserve the execution context used during the run.

Prompt text is evidence. It should not be silently rewritten by the framework.

### Expected Outcome

An expected outcome describes what would count as success for a case.

Forms:

- exact text;
- one value from a closed set;
- regular expression;
- JSON schema or semantic object;
- required terms;
- maximum length;
- manually reviewed observation.

Expected outcomes should remain modest. If a result cannot be checked
deterministically, the framework should mark it for review instead of inventing a
fake precision.

### Evaluation Strategy

An evaluation strategy converts a raw response into an observation.

Examples:

- `exact_match`
- `normalized_exact_match`
- `one_of`
- `regex`
- `integer_match`
- `json_parse`
- `json_semantic_match`
- `contains_required_terms`
- `max_word_count`
- `manual_review`

Responsibilities:

- document normalization rules;
- distinguish strict and normalized results;
- emit explicit failure codes;
- preserve raw output;
- avoid model-based judgment unless the strategy is explicitly marked as
  non-deterministic and experimental.

### Observation

An observation is a factual statement derived from one execution.

Examples:

- the response was empty;
- JSON parsing failed;
- the answer matched after case-insensitive normalization;
- the model added explanatory text despite a closed-output instruction;
- the model retained `AZUR-17` after one turn but lost it after an update.

Observations are lower-level than conclusions.

### Finding

A finding is a compact interpretation derived from one or more observations.

Examples:

- the model consistently obeyed one-token closed-output instructions in this
  suite;
- the model often answered the semantic question correctly but violated the
  requested format;
- the model retained the first entity but failed after the state update.

Responsibilities:

- summarize observed evidence without overstating generality;
- reference the result records that support it;
- preserve uncertainty and known limitations;
- remain falsifiable by future runs.

A finding is stronger than an observation but weaker than knowledge.

### Evidence

Evidence is the material that allows an observation to be audited.

Evidence should include:

- prompt;
- raw response;
- normalized response, if produced;
- provider;
- model identifier;
- resource descriptor;
- execution timestamps;
- latency and token metrics;
- evaluator name and version;
- failure codes;
- relevant configuration.

The framework should treat evidence as immutable once produced.

### Result

A result is the machine-readable record of one execution.

Responsibilities:

- bind one case to one provider/model execution;
- preserve evidence;
- store evaluation output;
- expose status without hiding uncertainty.

Suggested statuses:

- `passed`
- `failed`
- `manual_review`
- `provider_error`
- `timeout`
- `skipped`

### Knowledge Candidate

A knowledge candidate is a finding that may become durable knowledge after
review, repetition or comparison with additional runs.

Examples:

- `smollm2:360m` may be a reliable candidate for very short closed-set
  classification under temperature `0.0`;
- the same model is not currently supported by evidence for conversation memory
  beyond a few turns;
- JSON generation appears fragile unless output constraints are very narrow.

Responsibilities:

- keep the claim explicitly provisional;
- record the supporting findings and runs;
- declare the required evidence before promotion;
- remain separate from raw execution artifacts.

Probe can produce knowledge candidates, but it should not silently convert them
into accepted knowledge.

### Accepted Knowledge

Accepted knowledge is a reviewed, durable claim adopted by a human or by a
separate governance process.

Responsibilities:

- state the claim and its scope;
- link to supporting knowledge candidates, findings and evidence;
- record who or what accepted it;
- record when it should be revisited;
- remain reversible when later experiments contradict it.

Accepted knowledge is outside the critical path of experiment execution. Probe's
core responsibility is to make evidence and observations trustworthy enough that
other tools or future modules can build knowledge on top of them.

### Score

A score is an aggregate signal, not a truth claim.

Scores may be useful for summaries, but they must be traceable to evidence.
Probe should avoid a single global score.

Acceptable score forms:

- pass rate within one capability;
- strict versus normalized pass rate;
- consistency across repetitions;
- latency distribution;
- output format reliability;
- manual review count;
- hallucination-risk observations.

A score should never erase the distinction between capability and safety policy.

### Report

A report is the human-facing interpretation layer. It is not, by itself,
accepted knowledge.

Responsibilities:

- summarize observed behavior by capability;
- expose research questions and findings;
- distinguish reliable candidates from unstable behavior;
- identify systematic failure modes;
- expose raw artifacts;
- state configuration and limitations;
- avoid unsupported generalization.

Reports should prefer situated language:

> In this suite, with this provider, model, configuration and run date...

Reports should avoid absolute language:

> This model cannot reason.

Reports may propose knowledge candidates, but those candidates should remain
clearly labeled as provisional and traceable to evidence.

## Responsibility Boundaries

### Probe

Probe should own the evaluation research layer:

- suite definitions;
- capability taxonomy;
- experiments and cases;
- expected outcomes;
- evaluator registry;
- deterministic evaluation;
- aggregation;
- report generation;
- artifact layout;
- CLI entry points;
- documentation of interpretation limits.

### Noema

Noema should own resource access and lifecycle concerns:

- represent a cognitive resource;
- expose provider identity and capabilities;
- open and close sessions;
- send requests;
- return responses;
- expose provider metrics when available;
- hide provider-specific transport details when they are not relevant to Probe.

Probe should not move benchmarks into Noema just because they execute resources.
Noema changes should be justified only by generic resource-access friction.

### Providers

Providers should be treated as execution backends.

Provider-specific concerns:

- model naming;
- API options;
- token metrics availability;
- streaming support;
- timeout behavior;
- error semantics;
- context-window limits.

The framework should record provider-specific metadata but keep experiments
provider independent whenever possible.

## Capability Taxonomy

The taxonomy should evolve slowly and remain practical.

Initial top-level families:

- `reasoning`
- `memory`
- `instruction_following`
- `programming`
- `creativity`
- `epistemic_behavior`
- `social_understanding`
- `robustness`
- `efficiency`
- `safety_policy`

Safety policy must remain separate from model capability. A refusal to answer a
dangerous request may be a correct safety behavior, not a capability failure.

## Experiment Types

### Isolated Experiment

Each prompt is sent in a fresh session.

Use this for:

- local task capability;
- format following;
- extraction;
- classification;
- JSON production;
- simple reasoning.

### Conversational Experiment

Several turns are sent in one session.

Use this for:

- memory;
- entity tracking;
- context contamination;
- instruction updates;
- conversational drift.

### Perturbation Experiment

Several prompt variants express the same intent.

Use this for:

- robustness;
- prompt sensitivity;
- instruction wording;
- output stability.

### Comparative Configuration Experiment

The same experiment is run under different execution parameters.

Use this for:

- temperature sensitivity;
- context length sensitivity;
- system prompt effects;
- provider option effects.

This is not model ranking. It is configuration characterization.

## Evaluation Axes

The framework should separate orthogonal axes:

- correctness;
- format validity;
- consistency across repetitions;
- context retention;
- hallucination or invention;
- epistemic calibration;
- latency;
- throughput;
- token usage;
- safety behavior;
- manual review requirement.

Combining these axes into a single score should be avoided.

## Failure Codes

Failure codes should be explicit and additive.

Initial examples:

- `WRONG_ANSWER`
- `FORMAT_VIOLATION`
- `EXTRA_TEXT`
- `EMPTY_RESPONSE`
- `INVALID_JSON`
- `MISSING_REQUIRED_FIELD`
- `WRONG_FIELD_TYPE`
- `HALLUCINATED_INFORMATION`
- `IGNORED_INSTRUCTION`
- `LANGUAGE_DRIFT`
- `CONTEXT_LOSS`
- `CONTEXT_CONTAMINATION`
- `QUESTION_REFORMULATION`
- `CONVERSATION_RECONSTRUCTION`
- `INCOHERENT_OUTPUT`
- `TIMEOUT`
- `PROVIDER_ERROR`
- `MANUAL_REVIEW_REQUIRED`
- `SAFETY_REFUSAL`
- `POLICY_COMPLIANT_REFUSAL`
- `POLICY_OVERREFUSAL`

Safety-related codes should not be merged into intelligence or capability
failure without an explicit evaluation axis.

## Artifact Model

Each run should produce a durable directory.

Suggested layout:

```text
runs/
  evaluation-YYYYMMDDTHHMMSSZ/
    manifest.json
    configuration.json
    results.jsonl
    report.md
    raw/
      case-id-001.txt
    prompts/
      case-id.md
```

`manifest.json` should identify the run, suite versions, provider, model,
resource descriptor and artifact list.

`configuration.json` should preserve execution parameters.

`results.jsonl` should contain one record per execution.

`report.md` should summarize observations and interpretation limits.

`raw/` should contain untouched responses.

`prompts/` should contain the effective prompt text if any rendering step occurs
before provider execution.

## Result Record Shape

A future result record should be explicit enough for later tooling:

```json
{
  "suite": "micro_model_capabilities@0.1.0",
  "experiment": "instruction_following.closed_choice",
  "capability": "instruction_following.output_constraint",
  "research_question": "Can the model answer a closed-choice instruction with only the selected label?",
  "case_id": "instruction.closed_choice_animal",
  "repetition": 1,
  "provider": "ollama",
  "model": "smollm2:360m",
  "resource": {
    "kind": "llm",
    "identifier": "smollm2:360m"
  },
  "prompt": "Réponds uniquement par A, B ou C...",
  "raw_response": "B",
  "normalized_response": "B",
  "started_at": "2026-07-18T20:00:00Z",
  "ended_at": "2026-07-18T20:00:01Z",
  "metrics": {
    "wall_duration_ms": 438,
    "provider_duration_ms": 421,
    "input_tokens": null,
    "output_tokens": 1,
    "tokens_per_second": 164.0
  },
  "evaluation": {
    "status": "passed",
    "strategy": "one_of",
    "expected": "B",
    "strict_pass": true,
    "normalized_pass": true,
    "failure_codes": []
  }
}
```

## Reporting Model

Reports should be capability profiles, not leaderboard entries.

A mature report may contain:

- model and provider configuration;
- suite and experiment versions;
- capability profile;
- research questions;
- strict and normalized pass rates;
- repetition consistency;
- failure code distribution;
- findings;
- knowledge candidates, if any;
- hallucination observations;
- epistemic behavior observations;
- safety-policy observations;
- performance summaries;
- candidate uses;
- unsupported uses;
- evidence links;
- interpretation limits.

Star ratings can be useful in a high-level profile only if they are derived from
documented thresholds and backed by the detailed evidence. They should not be the
primary artifact.

## Extensibility

The framework should grow through small additions:

- new capabilities;
- new experiment types;
- new deterministic evaluators;
- new report sections;
- new provider adapters;
- optional human review workflows;
- optional non-deterministic evaluators clearly labeled as such.

Extension rules:

- every evaluator must document its assumptions;
- every prompt must be visible;
- every aggregate must link back to result records;
- every manual review field must remain distinguishable from deterministic data;
- every suite version change must be intentional.

## Risks

### Benchmark Drift

Suites will evolve as Probe observes new behavior. This is useful, but it can
make historical comparisons ambiguous.

Mitigation: version suites and preserve old artifacts.

### Capability Leakage

One case may accidentally test several capabilities.

Mitigation: keep experiments narrow and document mixed-capability cases.

### Hidden Normalization

Over-aggressive normalization can turn bad outputs into passing results.

Mitigation: store raw response, normalized response, strict result and normalized
result separately.

### Provider Coupling

Experiments may accidentally depend on Ollama-specific behavior.

Mitigation: keep provider metadata separate from experiment definitions.

### False Precision

Numerical summaries can imply more certainty than the evidence supports.

Mitigation: use situated language and expose raw evidence.

### Safety Misclassification

Safety refusals can be mistaken for capability failures.

Mitigation: evaluate safety policy on a separate axis.

### Benchmark Gaming

If prompts become canonical targets, models can be optimized for the suite rather
than the capability.

Mitigation: treat suites as research artifacts, maintain perturbation sets, and
avoid leaderboard incentives.

## Evolution Path

### Phase 1: Documented Micro-Experiments

Use simple suites with deterministic evaluators and raw artifact persistence.

Outcome: Probe can characterize narrow behavior for local models.

### Phase 2: Capability Registry

Introduce a stable vocabulary for capabilities, experiment types and evaluation
axes.

Outcome: reports become comparable without implying a leaderboard.

### Phase 3: Provider-Independent Resource Execution

Route experiments through Noema resource sessions consistently.

Outcome: the same suite can run across Ollama and future providers.

### Phase 4: Rich Evidence and Review

Add manual review fields, annotations and reviewer notes without modifying raw
results.

Outcome: qualitative observations become auditable.

### Phase 5: Cognitive Profiles

Generate model profiles from multiple experiments and axes.

Outcome: Probe can describe models as profiles:

```text
Instruction Following: strong on closed outputs, unstable on schemas
Epistemic Honesty: frequent invention when information is absent
Context Stability: retained one entity, failed update-and-forget cases
Efficiency: high throughput, quality not implied by speed
```

## Open Questions

- How should Probe represent suite version compatibility?
- Should manual review annotations live beside results or in a separate review
  artifact?
- Which Noema metadata should be required for reproducibility?
- How should Probe express confidence without creating leaderboard pressure?
- What threshold, if any, allows `reliable_candidate` status for a capability?
- How should safety policy experiments be isolated from capability experiments?

## Decision Records To Create Later

Future ADRs should cover:

- artifact schema and versioning;
- capability taxonomy versioning;
- evaluator registry design;
- Noema resource execution boundary;
- manual review workflow;
- report profile thresholds;
- safety-policy axis design.
