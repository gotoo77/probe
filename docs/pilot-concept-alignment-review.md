# Pilot Concept Alignment Review

This document cross-reviews the current Probe evaluation architecture against
the first concrete micro-model pilot.

It answers three questions:

- which concepts are already supported by the pilot;
- which concepts are still documentary or prospective;
- which real frictions justify the next evolution.

Reviewed local artifacts:

- `docs/evaluation-framework.md`
- `docs/cognitive-observatory-review.md`
- `suites/micro_model_capabilities.json`
- `src/probe_llm_chat/micro_model.py`

The first real `micro-model-*` report mentioned in prior discussion is not
present in this workspace. The review therefore does not infer findings from
that run's contents. It only uses the suite definition and runtime behavior
visible in the repository.

## Executive Summary

The pilot currently supports the lower empirical layers of the architecture:

```text
Execution
  -> Evidence
  -> Observation
  -> Result
  -> Report
```

The higher interpretation layers remain mostly documentary:

```text
Finding
  -> Behavior Pattern
  -> Knowledge Candidate
  -> Accepted Knowledge
  -> Capability Characterization
  -> Model Profile
```

That is appropriate. Probe should not materialize these higher layers before it
has enough repeated observations to justify them.

The next useful evolution is not a broad framework extraction. It is to make the
pilot declare more of its research intent and validity boundaries while keeping
the runtime simple.

## Two Complementary Chains

The two architecture documents now describe different but compatible chains.

### Knowledge Cycle

`evaluation-framework.md` describes a knowledge cycle:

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

This chain explains how claims become progressively more interpreted and
reviewable.

### Characterization Cycle

`cognitive-observatory-review.md` describes a characterization cycle:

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

This chain explains how repeated observations become a behavioral profile of a
resource.

These chains should remain distinct:

- the knowledge cycle is about epistemic consolidation;
- the characterization cycle is about building a model profile.

`Behavior Pattern`, `Knowledge Candidate` and `Capability Characterization`
should not be collapsed into the same concept.

## Concept Support Matrix

| Concept | Supported by pilot? | Evidence in current codebase | Notes |
| --- | --- | --- | --- |
| Resource | Partial | CLI passes provider/model; Noema is used in chat, not the micro-model runner | The pilot records provider/model but not a full Noema resource descriptor. |
| Configuration | Yes | `configuration.json`, timeout, repeat, temperature, filters, conversation flag | This is one of the strongest implemented areas. |
| Capability | Partial | suite categories approximate capability families | Categories are pragmatic, not yet a formal capability taxonomy. |
| Research Question | No | not present in suite schema | Currently implied by case/category naming. |
| Experiment | Partial | `micro_model_capabilities@0.1.0` behaves as one suite/pilot experiment | There is no explicit experiment object inside the suite. |
| Case | Yes | JSON case objects with `id`, `category`, `level`, `prompt`, `evaluation` | This is concrete and useful. |
| Execution | Yes | sequential invocation with repeat, warmup, progress and interruption handling | Execution is now observable enough for local runs. |
| Evidence | Yes | raw responses, prompts, metrics, timestamps, configuration, JSONL rows | Prompt rendering is not separately archived yet. |
| Observation | Partial | deterministic evaluator output and failure codes | Observations are encoded as evaluation results, not yet first-class records. |
| Result | Yes | one JSONL row per execution | Result persistence is the main durable artifact. |
| Report | Yes | generated Markdown summary | The report aggregates but does not yet create structured findings. |
| Finding | No | concept documented only | Report prose can imply findings, but no finding artifact exists. |
| Behavior Pattern | No | concept documented only | Needs multiple findings across cases/runs. |
| Knowledge Candidate | No | concept documented only | Should remain outside the pilot until review workflow exists. |
| Accepted Knowledge | No | intentionally outside runtime | Correctly not implemented. |
| Capability Characterization | Partial | category statuses such as `reliable_candidate` | These are run-local summaries, not durable characterizations. |
| Model Profile | No | concept documented only | Requires multiple suites and evidence-linked aggregation. |

## What The Pilot Already Supports Well

### Concrete Cases

The suite contains many narrow cases with stable identifiers and deterministic
expectations. This supports reproducibility and makes failures inspectable.

### Raw Evidence Preservation

The runtime writes raw responses, normalized responses, configuration,
timestamps, metrics, result rows and reports. That is enough to support later
review.

### Deterministic Evaluation

The implemented evaluators cover exact text, normalized text, closed-set
answers, integers, JSON parsing, JSON semantic match, required terms and manual
review markers.

This is aligned with the philosophy of explainable evaluation.

### Progress And Partial Runs

The experimental runner now surfaces progress before invocation and persists
results incrementally. Interrupted runs can still produce a manifest and report.

This is important for observability of the observatory itself.

### Failure Codes

Failure codes are now machine-readable and can become the raw material for
future behavior-pattern detection.

## What Is Still Only Documentary

### Research Questions

The suite categories imply research questions, but they do not state them.

Example implied question:

> Can this resource obey one-token closed-output instructions?

This should eventually be explicit suite metadata, but it does not require a new
runtime abstraction yet.

### Findings

The current report can show pass rates and category statuses, but it does not
emit structured findings such as:

> The model answered the semantic intent correctly but violated the output
> format in 8 of 12 closed-output cases.

That is fine for now. Findings require more careful aggregation rules.

### Behavior Patterns

Behavior patterns require repetition across cases, categories or runs.

The pilot has the raw ingredients, especially failure codes and repeated cases,
but it does not yet identify patterns such as `language_drift` or
`schema_fragility`.

### Knowledge Candidates

The runtime should not currently create knowledge candidates.

That would be premature. A knowledge candidate should come after review of
findings across multiple runs or configurations.

### Model Profile

A model profile requires more than one suite and a stable way to connect
findings to capability characterizations.

The micro-model pilot is not enough by itself.

## Frictions Observed From The Pilot

### Missing Report Artifact In This Workspace

The reported first run directory is not present locally. This may be due to a
workspace copy, environment materialization, or prior filesystem state.

Architectural implication:

- run artifacts are central evidence;
- documentation and review should record when evidence is unavailable;
- future tooling may need an explicit artifact index or import/export story.

### Git Is Not Available In This Workspace

The shell does not see this directory as a Git repository. That limits the
ability to audit diffs or confirm uncommitted changes.

Architectural implication:

- Probe should not rely on Git availability for runtime evidence persistence;
- Codex-side reviews should avoid claiming exhaustive Git-based change
  accounting in this environment.

### Suite Metadata Is Still Thin

Cases have categories and levels, but the suite does not declare:

- research questions;
- validity threats;
- deterministic baselines;
- known confounds;
- intended interpretation boundaries.

This is the most justified next evolution.

### Report Is Aggregative, Not Interpretive

The report summarizes categories, failures and performance. It does not yet
produce structured findings or behavior patterns.

That is acceptable. The next step should be cautious: add better report sections
only after reviewing real result rows.

### Resource Boundary Is Only Partially Exercised

The chat path uses Noema resource/session concepts. The micro-model runner
records provider/model and calls Ollama through Probe's current adapter path.

This is not a flaw yet. The pilot is still Probe-owned. A future generic runner
may need richer Noema resource descriptors in evidence, but that should be
driven by actual provider-independent runs.

## Recommended Next Evolution

The next step should be small and evidence-driven.

### 1. Add Suite-Level Research Metadata

Add documentation or metadata for:

- research questions;
- what the suite probes;
- what it does not probe;
- known validity threats;
- deterministic baselines that would likely outperform a model;
- interpretation limits.

This can remain in JSON fields or adjacent Markdown. It does not need a new
runtime framework yet.

### 2. Review A Real Result File Before Adding Findings

Before implementing structured findings, inspect an actual `results.jsonl` and
`report.md` from a run.

Questions to answer:

- Which failure codes occur repeatedly?
- Are failures mostly semantic, format-related or provider-related?
- Does `normalized_pass` hide meaningful strict failures?
- Which categories are too broad?
- Which cases are ambiguous or poorly designed?

### 3. Introduce Behavior Pattern Vocabulary As Documentation First

Start with a documented vocabulary, not automatic detection.

Candidate pattern names:

- `format_violation_after_correct_answer`
- `closed_output_stability`
- `schema_fragility`
- `missing_information_invention`
- `language_drift`
- `context_reconstruction`
- `prompt_form_sensitivity`

### 4. Keep Knowledge Candidates Out Of Runtime For Now

Knowledge candidates should require either:

- human review;
- repeated runs;
- cross-configuration consistency;
- cross-suite support.

The pilot does not meet that bar yet.

## Boundary To Preserve

The current implementation should be described as:

```text
micro_model_capabilities.json: pilot suite
micro_model.py: specialized experimental runner
evaluation-framework.md: conceptual framework
cognitive-observatory-review.md: architectural identity review
```

It should not yet be described as:

```text
generic cognitive benchmark framework
model profile engine
knowledge synthesis system
```

That boundary keeps the project honest.

## Conclusion

Probe is beginning to operate like its own observatory, but only at the lower
empirical layers today.

The pilot already supports execution, evidence, observations, results and
reports. It does not yet support durable findings, behavior patterns, knowledge
candidates or model profiles.

That is the right state for this phase.

The next architectural move should be to enrich suite intent and validity
documentation, then let real result review determine whether structured findings
or behavior-pattern vocabulary are justified.
